"""Tailored documents against LOCAL Supabase: building from a real profile,
the approval gate before download, both file formats, versions kept apart,
deletion, the user AI budget, and one user never reaching another's documents.

Skipped (not passed) when the test Supabase stack is not running."""

import io
import uuid
from datetime import datetime, timezone

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from pypdf import PdfReader

import app.core.security as security
from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.documents import service as documents
from app.llm.provider import LLMError, LLMResult
from app.main import app
from tests.local_supabase import SKIP_REASON, create_user, delete_user, local_supabase_available

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)

JOB_DESCRIPTION = (
    "We need a backend developer in Pune. Must have Python and PostgreSQL. Experience building "
    "REST APIs is required for this role. Docker is a plus. Freshers are welcome to apply.")


@pytest.fixture
def ns():
    return f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture
def settings(ns):
    return Settings(_env_file=None, usage_namespace=ns)


@pytest.fixture
def db(ns):
    client = get_service_client()
    made: dict[str, list[str]] = {"jobs": []}
    yield client, made
    if made["jobs"]:
        client.table("generated_documents").delete().in_("job_id", made["jobs"]).execute()
        client.table("job_matches").delete().in_("job_id", made["jobs"]).execute()
        client.table("job_embeddings").delete().in_("job_id", made["jobs"]).execute()
        client.table("jobs").delete().in_("id", made["jobs"]).execute()
    client.table("service_usage").delete().like("kind", f"{ns}%").execute()


@pytest.fixture
def api():
    app.dependency_overrides.clear()
    security._jwks_client = None
    with TestClient(app) as client:
        yield client


@pytest.fixture
def users():
    made = [create_user(), create_user()]
    yield [(uid, {"Authorization": f"Bearer {token}"}) for uid, token in made]
    for uid, _ in made:
        delete_user(uid)


def _job(client, made, **over) -> dict:
    row = {"source": "schema_org", "external_id": f"doc-{uuid.uuid4().hex[:10]}",
           "title": "Backend Developer", "description": JOB_DESCRIPTION, "company_name": "Testco",
           "cities": ["pune"], "location": "Pune, India", "location_confirmed": True,
           "experience_level": "fresher", "experience_evidence": "Freshers are welcome",
           "employment_type": "full_time", "status": "open"}
    row.update(over)
    created = client.table("jobs").insert(row).execute().data[0]
    made["jobs"].append(created["id"])
    return created


def _profile(client, user_id: str, *, confirmed: bool = True) -> None:
    now = datetime.now(timezone.utc).isoformat()
    client.table("profiles").upsert({"user_id": user_id, "full_name": "Priya Sharma",
                                     "phone": "+91 90000 00000", "location": "Pune"},
                                    on_conflict="user_id").execute()
    items = [
        ("experience", {"title": "Software Development Intern", "organization": "Demo Fintech Pvt Ltd",
                        "start_date": "May 2024", "end_date": "July 2024",
                        "description": "Built REST APIs with Python and cut page load time by 30%"}),
        ("skill", {"name": "Python"}),
        ("skill", {"name": "REST APIs"}),
        ("education", {"institution": "Sample Institute of Technology", "degree": "B.Tech",
                       "field_of_study": "Computer Science", "grade": "8.4/10"}),
    ]
    rows = []
    for category, data in items:
        row = {"user_id": user_id, "category": category, "data": data, "source": "user",
               "verified_status": "user_entered",
               "review_status": "confirmed" if confirmed else "needs_review",
               "confirmed_at": now if confirmed else None}
        if not confirmed:
            resume = client.table("resumes").insert({
                "user_id": user_id, "file_path": f"{user_id}/r.pdf", "file_name": "r.pdf",
                "status": "needs_review"}).execute().data[0]
            row.update({"source": "resume", "resume_id": resume["id"],
                        "source_text": str(data.get("name") or data.get("title") or "item"),
                        "verified_status": "verified"})
        rows.append(row)
    client.table("profile_items").insert(rows).execute()


class Honest:
    """A model that stays inside the profile's own words."""

    model = "fake-honest"

    def complete_json(self, *, system, user, **kwargs):
        import re
        ids = dict(re.findall(r'"id": "([^"]+)", "kind": "([^"]+)"', user))
        experience = next((i for i, k in ids.items() if k == "experience"), None)
        return LLMResult(content={
            "summary": [{"item_id": experience, "section": "summary",
                         "text": "Built REST APIs with Python"}] if experience else [],
            "lines": [{"item_id": experience, "section": "experience",
                       "text": "Built REST APIs with Python and cut page load time by 30%"}]
                     if experience else [],
            "cover_letter": [{"item_id": experience, "section": "body",
                              "text": "I have built REST APIs with Python"}] if experience else [],
            "answers": [{"key": "why_this_role", "answer": "I have built REST APIs with Python",
                         "item_ids": [experience] if experience else []}],
        }, model=self.model, input_tokens=900, output_tokens=300)


class Inventing:
    """A model that adds things the profile does not say."""

    model = "fake-inventing"

    def __init__(self) -> None:
        self.calls = 0

    def complete_json(self, *, system, user, **kwargs):
        import re
        self.calls += 1
        ids = dict(re.findall(r'"id": "([^"]+)", "kind": "([^"]+)"', user))
        experience = next((i for i, k in ids.items() if k == "experience"), None)
        return LLMResult(content={
            "summary": [], "cover_letter": [], "answers": [],
            "lines": [{"item_id": experience, "section": "experience",
                       "text": "Led a team of 15 at Google using Kubernetes for 8 years"}],
        }, model=self.model, input_tokens=900, output_tokens=300)


class Broken:
    model = "fake-broken"

    def complete_json(self, **kwargs):
        raise LLMError("ai_unavailable", "no")


# ------------------------------------------------------------- building
def test_a_document_is_built_from_the_confirmed_profile(db, settings, users):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    job = _job(client, made)

    result = documents.build(client, settings, user_id, job, kind="resume", provider=Honest())
    text = " ".join(b["text"] for b in result.blocks)
    assert "Priya Sharma" in text, "contact details are added by code"
    assert "+91 90000 00000" in text
    assert "Demo Fintech Pvt Ltd" in text and "May 2024 - July 2024" in text
    assert "B.Tech" in text and "8.4/10" in text
    assert result.rejected == []
    assert {m["name"] for m in result.missing_skills} == {"PostgreSQL", "Docker"}
    assert "PostgreSQL" not in text, "a skill the person lacks is never written in"
    assert result.ai_used and result.input_tokens > 0


def test_an_unconfirmed_profile_is_refused(db, settings, api, users):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id, confirmed=False)
    job = _job(client, made)

    with pytest.raises(documents.NothingToUse):
        documents.build(client, settings, user_id, job, kind="resume", provider=Honest())

    response = api.post("/documents", headers=headers,
                        json={"job_id": job["id"], "document_type": "resume"})
    assert response.status_code == 409
    assert "confirm" in response.json()["error"]["message"].lower()


def test_invented_claims_are_rejected_and_the_model_is_asked_once_more(db, settings, users):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    job = _job(client, made)

    provider = Inventing()
    result = documents.build(client, settings, user_id, job, kind="resume", provider=provider)
    assert provider.calls == 2, "one retry, then the profile's own words"
    assert result.rejected, "the invented line is reported"
    reasons = " ".join(r for line in result.rejected for r in line["reasons"])
    assert "Kubernetes" in reasons and "Google" in reasons and "15" in reasons

    text = " ".join(b["text"] for b in result.blocks)
    assert "Google" not in text and "Kubernetes" not in text
    assert "Demo Fintech Pvt Ltd" in text, "the real employer is still there"


def test_when_the_model_cannot_be_reached_nothing_is_tailored(db, settings, api, users):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    job = _job(client, made)

    with pytest.raises(documents.AIUnavailable):
        documents.build(client, settings, user_id, job, kind="resume", provider=Broken())

    # With no model at all the profile is still written out as it stands.
    result = documents.build(client, settings, user_id, job, kind="resume", provider=None)
    assert result.ai_used is False
    assert "Demo Fintech Pvt Ltd" in " ".join(b["text"] for b in result.blocks)


def test_the_user_budget_is_what_pays_for_a_document(db, settings, users):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    job = _job(client, made)
    ns = settings.usage_namespace

    documents.build(client, settings, user_id, job, kind="resume", provider=Honest())
    used = {r["kind"]: float(r["amount"]) for r in
            client.table("service_usage").select("kind,amount").like("kind", f"{ns}%").execute().data}
    assert used.get(f"{ns}llm_tokens:user", 0) > 0, "the user budget pays"
    assert used.get(f"{ns}llm_tokens:jobs", 0) == 0, "no background budget is touched"
    assert used.get(f"{ns}llm_tokens:discovery", 0) == 0


def test_a_spent_budget_says_so_clearly(db, settings, api, users):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    job = _job(client, made)
    # A budget of nothing: the attempt is refused before anything is sent.
    spent = Settings(_env_file=None, usage_namespace=settings.usage_namespace,
                     user_daily_llm_token_limit=1)
    with pytest.raises(documents.BudgetSpent):
        documents.build(client, spent, user_id, job, kind="resume", provider=Honest())


# --------------------------------------------- the API, approval and files
def test_a_draft_cannot_be_downloaded_until_it_is_approved(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    job = _job(client, made)
    monkeypatch.setattr("app.documents.router.get_llm_provider", lambda *_: Honest())

    created = api.post("/documents", headers=headers,
                       json={"job_id": job["id"], "document_type": "resume"})
    assert created.status_code == 201, created.text
    document = created.json()
    assert document["status"] == "draft"
    assert document["docx_path"] is None and document["pdf_path"] is None

    early = api.get(f"/documents/{document['id']}/download/pdf", headers=headers)
    assert early.status_code == 409
    assert "approve" in early.json()["error"]["message"].lower()

    approved = api.post(f"/documents/{document['id']}/approve", headers=headers)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    for file_format, head in (("docx", b"PK"), ("pdf", b"%PDF-")):
        got = api.get(f"/documents/{document['id']}/download/{file_format}", headers=headers)
        assert got.status_code == 200, got.text
        assert got.content[:len(head)] == head
        assert "attachment" in got.headers["content-disposition"]

    # Both files really contain the profile's words.
    pdf = api.get(f"/documents/{document['id']}/download/pdf", headers=headers).content
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Priya Sharma" in text and "Demo Fintech Pvt Ltd" in text
    docx = api.get(f"/documents/{document['id']}/download/docx", headers=headers).content
    docx_text = "\n".join(p.text for p in DocxDocument(io.BytesIO(docx)).paragraphs)
    assert "Priya Sharma" in docx_text and "Demo Fintech Pvt Ltd" in docx_text


def test_an_edit_is_marked_as_the_users_own_and_takes_back_approval(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    job = _job(client, made)
    monkeypatch.setattr("app.documents.router.get_llm_provider", lambda *_: Honest())
    document = api.post("/documents", headers=headers, json={"job_id": job["id"]}).json()
    api.post(f"/documents/{document['id']}/approve", headers=headers)

    blocks = document["blocks"] + [{"text": "I also mentor juniors", "item_id": None,
                                    "category": "experience", "origin": "reworded",
                                    "editable": True, "section": "experience"}]
    edited = api.patch(f"/documents/{document['id']}", headers=headers, json={"blocks": blocks})
    assert edited.status_code == 200
    body = edited.json()
    assert body["status"] == "draft", "editing takes back approval"
    assert body["docx_path"] is None
    mine = [b for b in body["blocks"] if b["text"] == "I also mentor juniors"]
    assert mine and mine[0]["origin"] == "user", "what the person wrote is marked as theirs"

    # And it cannot be downloaded again until it is approved again.
    assert api.get(f"/documents/{document['id']}/download/pdf", headers=headers).status_code == 409


def test_versions_are_kept_apart_and_the_original_resume_is_untouched(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    job = _job(client, made)
    monkeypatch.setattr("app.documents.router.get_llm_provider", lambda *_: Honest())

    first = api.post("/documents", headers=headers, json={"job_id": job["id"]}).json()
    second = api.post("/documents", headers=headers,
                      json={"job_id": job["id"], "document_type": "cover_letter"}).json()
    assert first["id"] != second["id"]
    listed = api.get("/documents", headers=headers).json()
    assert {d["id"] for d in listed} >= {first["id"], second["id"]}
    assert {d["document_type"] for d in listed} >= {"resume", "cover_letter"}

    # The profile items and the resume row are exactly as they were.
    items = client.table("profile_items").select("id,data").eq("user_id", user_id).execute().data
    assert any(i["data"].get("organization") == "Demo Fintech Pvt Ltd" for i in items)
    assert len(items) == 4


def test_deleting_a_version_removes_its_files(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    job = _job(client, made)
    monkeypatch.setattr("app.documents.router.get_llm_provider", lambda *_: Honest())
    document = api.post("/documents", headers=headers, json={"job_id": job["id"]}).json()
    api.post(f"/documents/{document['id']}/approve", headers=headers)
    path = api.get(f"/documents/{document['id']}", headers=headers).json()["pdf_path"]

    assert api.delete(f"/documents/{document['id']}", headers=headers).status_code == 204
    assert api.get(f"/documents/{document['id']}", headers=headers).status_code == 404
    with pytest.raises(Exception):
        client.storage.from_("documents").download(path)


def test_one_user_cannot_reach_another_users_documents(db, settings, api, users, monkeypatch):
    client, made = db
    (a_id, a), (b_id, b) = users
    _profile(client, a_id)
    job = _job(client, made)
    monkeypatch.setattr("app.documents.router.get_llm_provider", lambda *_: Honest())
    document = api.post("/documents", headers=a, json={"job_id": job["id"]}).json()
    api.post(f"/documents/{document['id']}/approve", headers=a)

    assert api.get("/documents", headers=b).json() == []
    assert api.get(f"/documents/{document['id']}", headers=b).status_code == 404
    assert api.patch(f"/documents/{document['id']}", headers=b, json={"blocks": []}).status_code == 404
    assert api.post(f"/documents/{document['id']}/approve", headers=b).status_code == 404
    assert api.get(f"/documents/{document['id']}/download/pdf", headers=b).status_code == 404
    assert api.delete(f"/documents/{document['id']}", headers=b).status_code == 404
    assert api.get(f"/documents/{document['id']}").status_code == 401
    # A's document is still there and still approved.
    assert api.get(f"/documents/{document['id']}", headers=a).json()["status"] == "approved"


def test_a_draft_email_is_offered_but_never_sent(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    company = client.table("companies").insert({"name": "Testco", "domain": f"testco-{uuid.uuid4().hex[:6]}.test",
                                                "city": "Pune", "status": "verified"}).execute().data[0]
    client.table("company_contacts").insert({
        "company_id": company["id"], "contact_type": "email", "purpose": "hiring",
        "value": "careers@testco.test", "source_url": "https://testco.test/careers"}).execute()
    job = _job(client, made, company_id=company["id"])
    monkeypatch.setattr("app.documents.router.get_llm_provider", lambda *_: Honest())

    document = api.post("/documents", headers=headers, json={"job_id": job["id"]}).json()
    assert document["hr_email"] == "careers@testco.test"
    draft = document["email_draft"]
    assert draft["to"] == "careers@testco.test"
    assert "Backend Developer" in draft["subject"]
    assert "sent" in (draft["note"] or "").lower()

    client.table("company_contacts").delete().eq("company_id", company["id"]).execute()
    client.table("companies").delete().eq("id", company["id"]).execute()
