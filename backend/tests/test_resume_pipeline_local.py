"""End-to-end resume pipeline against LOCAL Supabase, with a fake LLM:
upload -> background processing -> review -> confirm, plus re-upload diffs,
retry, stuck-job recovery, daily limits, deletion, bad files, prompt
injection, invalid LLM output, missing LLM key, cross-user access and logs.

Skipped (not passed) when local Supabase is not running."""

import hashlib
import io
import json
import logging
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.core.config import Settings, get_settings
from app.core.logging import JsonFormatter
from app.core.supabase_client import get_service_client
from app.llm.provider import LLMError
from app.main import app
from app.resumes import processing
from tests import sample_files as samples
from tests.fake_llm import ScriptedLLM, item, output, quote_extractor
from tests.local_supabase import (
    LOCAL_SUPABASE_URL,
    SKIP_REASON,
    create_user,
    delete_user,
    local_supabase_available,
    rest_headers,
    service_headers,
)

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)


# ------------------------------------------------------------------ helpers

@pytest.fixture
def api():
    app.dependency_overrides.clear()
    security._jwks_client = None
    with TestClient(app) as client:
        yield client


def _remove_user_files(user_id: str) -> None:
    listing = httpx.post(f"{LOCAL_SUPABASE_URL}/storage/v1/object/list/resumes", headers=service_headers(),
                         json={"prefix": f"{user_id}/", "limit": 100}, timeout=10)
    names = [f"{user_id}/{o['name']}" for o in (listing.json() if listing.status_code == 200 else [])]
    if names:
        httpx.request("DELETE", f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes", headers=service_headers(),
                      json={"prefixes": names}, timeout=10)


class User:
    def __init__(self) -> None:
        self.id, self.token = create_user()
        self.headers = {"Authorization": f"Bearer {self.token}"}


@pytest.fixture
def user():
    u = User()
    yield u
    _remove_user_files(u.id)
    delete_user(u.id)


@pytest.fixture
def other_user():
    u = User()
    yield u
    _remove_user_files(u.id)
    delete_user(u.id)


def upload(api, u: User, name: str, data: bytes, consent: bool = True):
    return api.post("/resumes", headers=u.headers, files={"file": (name, io.BytesIO(data), "application/octet-stream")},
                    data={"ai_consent": "true" if consent else "false"})


def upload_sample(api, u: User, sample: str) -> dict:
    name, data = samples.sample_resume_file(sample)
    response = upload(api, u, name, data)
    assert response.status_code == 201, response.text
    return response.json()


# Every run of this module gets its own usage counters, so the shared daily
# AI budgets are not spent by testing. Without this the counters add up across
# runs and a later run is refused for reaching a real daily limit.
USAGE_NAMESPACE = f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture(autouse=True, scope="module")
def _clean_usage():
    yield
    get_service_client().table("service_usage").delete() \
        .like("kind", f"{USAGE_NAMESPACE}%").execute()


def settings(**overrides) -> Settings:
    return get_settings().model_copy(update={"usage_namespace": USAGE_NAMESPACE, **overrides})


def run_worker(llm=None, *, no_llm: bool = False, **overrides) -> int:
    """Processes queued resumes until none is left; returns how many ran."""
    factory = (lambda: None) if no_llm else (lambda: llm)
    count = 0
    while processing.process_next_job(factory, settings(**overrides)):
        count += 1
        assert count < 20, "worker did not settle"
    return count


def items_of(api, u: User, resume_id: str | None = None) -> list[dict]:
    params = {"resume_id": resume_id} if resume_id else {}
    response = api.get("/profile-items", headers=u.headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def service_rows(table: str, **filters) -> list[dict]:
    params = {k: f"eq.{v}" for k, v in filters.items()}
    response = httpx.get(f"{LOCAL_SUPABASE_URL}/rest/v1/{table}", headers=service_headers(), params=params, timeout=10)
    response.raise_for_status()
    return response.json()


def service_patch(table: str, row_id: str, patch: dict) -> None:
    httpx.patch(f"{LOCAL_SUPABASE_URL}/rest/v1/{table}", headers=service_headers(),
                params={"id": f"eq.{row_id}"}, json=patch, timeout=10).raise_for_status()


def storage_object(path: str) -> httpx.Response:
    return httpx.get(f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{path}", headers=service_headers(), timeout=10)


# -------------------------------------------------------------- happy path

def test_upload_process_review_confirm(api, user):
    name, original = samples.sample_resume_file("fresher_pdf")
    response = upload(api, user, name, original)
    assert response.status_code == 201, response.text
    resume = response.json()
    assert resume["status"] == "uploaded" and resume["file_kind"] == "pdf" and resume["ai_consent_at"]

    llm = ScriptedLLM(quote_extractor)
    assert run_worker(llm) == 1

    resume = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
    assert resume["status"] == "needs_review", resume
    assert resume["extracted_contact"]["emails"] == ["ananya.rao.sample@example.com"]
    assert resume["extracted_contact"]["phones"] == ["+91 98765 43210"]
    assert "https://github.com/ananya-sample" in resume["extracted_contact"]["links"]
    assert resume["stats"]["items_extracted"] == 10 and resume["stats"]["items_dropped"] == 0
    assert resume["stats"]["fields_cleared"] == 0 and resume["stats"]["input_tokens"] > 0

    # The LLM never saw the email address or phone number.
    sent = llm.calls[0]["user"]
    assert "ananya.rao.sample@example.com" not in sent and "98765 43210" not in sent
    assert "[EMAIL]" in sent and "[PHONE]" in sent

    items = items_of(api, user, resume["id"])
    assert {i["category"] for i in items} == {"education", "internship", "project", "skill", "certification", "achievement"}
    stored_text = service_rows("resume_texts", resume_id=resume["id"])[0]["redacted_text"]
    assert "ananya.rao.sample@example.com" not in stored_text
    for i in items:
        assert i["user_id"] == user.id and i["resume_id"] == resume["id"]
        assert i["source"] == "resume" and i["verified_status"] == "verified"
        assert i["review_status"] == "needs_review" and i["change_type"] == "new"
        assert i["source_text"] in stored_text  # the exact quote exists in the resume
    assert len({i["id"] for i in items}) == len(items)

    confirmed = api.post("/profile-items/confirm-all", headers=user.headers, json={"resume_id": resume["id"]})
    assert confirmed.status_code == 200 and len(confirmed.json()) == len(items)
    assert api.get(f"/resumes/{resume['id']}", headers=user.headers).json()["status"] == "completed"

    # The original file is stored unchanged.
    path = service_rows("resumes", id=resume["id"])[0]["file_path"]
    assert path.startswith(f"{user.id}/") and name not in path
    assert hashlib.sha256(storage_object(path).content).hexdigest() == hashlib.sha256(original).hexdigest()


def test_docx_resume_is_processed(api, user):
    resume = upload_sample(api, user, "experienced_docx")
    run_worker(ScriptedLLM(quote_extractor))
    items = items_of(api, user, resume["id"])
    assert {(i["category"], i["data"].get("organization") or i["data"].get("institution")) for i in items} >= {
        ("experience", "Placeholder Systems Ltd"), ("education", "Demo College of Engineering")}


def test_manual_add_edit_and_delete_with_confirmation(api, user):
    added = api.post("/profile-items", headers=user.headers,
                     json={"category": "project", "data": {"name": "Hand-entered project", "technologies": ["Go"],
                                                           "unknown_field": "dropped"}})
    assert added.status_code == 201, added.text
    item_row = added.json()
    assert item_row["source"] == "user" and item_row["verified_status"] == "user_entered"
    assert item_row["review_status"] == "confirmed" and item_row["resume_id"] is None
    assert "unknown_field" not in item_row["data"]

    missing = api.post("/profile-items", headers=user.headers, json={"category": "skill", "data": {"name": " "}})
    assert missing.status_code == 400

    edited = api.patch(f"/profile-items/{item_row['id']}", headers=user.headers,
                       json={"data": {"name": "Renamed project"}})
    assert edited.status_code == 200 and edited.json()["verified_status"] == "user_entered"

    # Deleting a confirmed item needs an explicit confirmation.
    refused = api.delete(f"/profile-items/{item_row['id']}", headers=user.headers)
    assert refused.status_code == 409
    assert api.delete(f"/profile-items/{item_row['id']}", headers=user.headers,
                      params={"confirm_delete": "true"}).status_code == 204
    assert items_of(api, user) == []


def test_editing_a_resume_item_marks_it_user_edited(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    skill = next(i for i in items_of(api, user, resume["id"]) if i["category"] == "skill")
    edited = api.patch(f"/profile-items/{skill['id']}", headers=user.headers, json={"data": {"name": "Python 3"}})
    assert edited.status_code == 200
    assert edited.json()["verified_status"] == "user_edited"
    assert edited.json()["source_text"] == skill["source_text"]  # the quote is kept as evidence


# ------------------------------------------------- re-upload never overwrites

def test_new_resume_never_overwrites_confirmed_items(api, user):
    first = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    api.post("/profile-items/confirm-all", headers=user.headers, json={"resume_id": first["id"]})
    confirmed_before = {i["id"]: i for i in items_of(api, user)}

    # Second resume: same internship with a new title, same skills, a new skill.
    lines = [line.replace("Software Development Intern", "Backend Engineering Intern")
             for line in samples.SAMPLE_RESUMES["fresher_pdf"]] + ["Docker"]
    second_resp = upload(api, user, "updated.pdf", samples.pdf_from_lines(lines))
    second = second_resp.json()

    def second_model(user_message: str) -> dict:
        result = quote_extractor(user_message)
        for entry in result["internships"]:
            entry["title"] = "Backend Engineering Intern"
        result["skills"].append(item("skill", "Docker", name="Docker"))
        return result

    run_worker(ScriptedLLM(second_model))

    # Confirmed items are untouched.
    for item_id, before in confirmed_before.items():
        after = next(i for i in items_of(api, user) if i["id"] == item_id)
        assert after["data"] == before["data"] and after["review_status"] == "confirmed"

    new_items = items_of(api, user, second["id"])
    by_type = {}
    for i in new_items:
        by_type.setdefault(i["change_type"], []).append(i)
    changed = by_type["changed"]
    assert len(changed) == 1 and changed[0]["category"] == "internship"
    assert confirmed_before[changed[0]["matches_item_id"]]["data"]["title"] == "Software Development Intern"
    assert {i["data"]["name"] for i in by_type["new"]} == {"Docker"}
    assert len(by_type["same"]) == len(confirmed_before) - 1

    # A changed item can't be blindly confirmed: the user must choose.
    assert api.post(f"/profile-items/{changed[0]['id']}/confirm", headers=user.headers).status_code == 409
    used = api.post(f"/profile-items/{changed[0]['id']}/resolve", headers=user.headers, json={"action": "use_new"})
    assert used.status_code == 200 and used.json()["review_status"] == "confirmed"
    remaining_ids = {i["id"] for i in items_of(api, user)}
    assert changed[0]["matches_item_id"] not in remaining_ids  # old version removed by the user's choice

    for duplicate in by_type["same"]:
        r = api.post(f"/profile-items/{duplicate['id']}/resolve", headers=user.headers, json={"action": "keep_existing"})
        assert r.status_code == 200
    api.post(f"/profile-items/{by_type['new'][0]['id']}/confirm", headers=user.headers)
    assert api.get(f"/resumes/{second['id']}", headers=user.headers).json()["status"] == "completed"


# --------------------------------------------------------------- deletion

def test_deleting_a_resume_asks_before_removing_confirmed_items(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    items = items_of(api, user, resume["id"])
    api.post(f"/profile-items/{items[0]['id']}/confirm", headers=user.headers)
    path = service_rows("resumes", id=resume["id"])[0]["file_path"]

    refused = api.delete(f"/resumes/{resume['id']}", headers=user.headers)
    assert refused.status_code == 409
    assert refused.json()["error"]["message"]["count"] == 1
    assert storage_object(path).status_code == 200

    assert api.delete(f"/resumes/{resume['id']}", headers=user.headers,
                      params={"delete_confirmed_items": "true"}).status_code == 204
    assert storage_object(path).status_code in (400, 404)
    assert service_rows("resumes", id=resume["id"]) == []
    assert service_rows("resume_texts", resume_id=resume["id"]) == []
    assert service_rows("profile_items", resume_id=resume["id"]) == []


def test_resume_without_confirmed_items_is_deleted_directly_and_can_be_uploaded_again(api, user):
    first = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    assert api.delete(f"/resumes/{first['id']}", headers=user.headers).status_code == 204
    assert items_of(api, user) == []
    again = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    assert api.get(f"/resumes/{again['id']}", headers=user.headers).json()["status"] == "needs_review"
    assert len(items_of(api, user)) == 10


# ------------------------------------------------- failures, retry, recovery

def test_invalid_llm_output_fails_and_can_be_retried(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM({"education": "not a list"}))
    failed = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
    assert failed["status"] == "failed" and failed["error_code"] == "ai_invalid_output"
    assert failed["can_retry"] and failed["message"]
    assert items_of(api, user) == []

    retried = api.post(f"/resumes/{resume['id']}/retry", headers=user.headers)
    assert retried.status_code == 200 and retried.json()["status"] == "uploaded"
    run_worker(ScriptedLLM(quote_extractor))
    assert api.get(f"/resumes/{resume['id']}", headers=user.headers).json()["status"] == "needs_review"


def test_transient_llm_errors_retry_automatically_up_to_the_limit(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    llm = ScriptedLLM(LLMError("ai_timeout", "slow"))
    runs = run_worker(llm, resume_max_attempts=3)
    assert runs == 3 and len(llm.calls) == 3
    final = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
    assert final["status"] == "failed" and final["error_code"] == "ai_timeout" and final["can_retry"]


def test_job_stuck_after_a_restart_is_recovered(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    claimed = processing.claim_next(settings())
    assert claimed["id"] == resume["id"]
    # Simulate the server dying here: status stays "processing".
    assert api.get(f"/resumes/{resume['id']}", headers=user.headers).json()["status"] == "processing"
    assert run_worker(ScriptedLLM(quote_extractor)) == 0  # not stale yet, left alone

    service_patch("resumes", resume["id"], {"processing_started_at": "2000-01-01T00:00:00Z"})
    assert run_worker(ScriptedLLM(quote_extractor)) == 1
    recovered = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
    assert recovered["status"] == "needs_review" and recovered["attempts"] == 2


def test_job_stuck_too_many_times_is_marked_failed(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    service_patch("resumes", resume["id"], {"status": "processing", "attempts": 3,
                                            "processing_started_at": "2000-01-01T00:00:00Z"})
    assert run_worker(ScriptedLLM(quote_extractor), resume_max_attempts=3) == 0
    final = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
    assert final["status"] == "failed" and final["error_code"] == "too_many_attempts" and final["can_retry"]


def test_daily_llm_limit_per_user(api, user):
    first = upload_sample(api, user, "fresher_pdf")
    second = upload_sample(api, user, "experienced_docx")
    llm = ScriptedLLM(quote_extractor)
    run_worker(llm, llm_daily_limit_per_user=1)
    statuses = {r["id"]: r for r in api.get("/resumes", headers=user.headers).json()}
    assert statuses[first["id"]]["status"] == "needs_review"
    assert statuses[second["id"]]["status"] == "failed"
    assert statuses[second["id"]]["error_code"] == "daily_limit_reached"
    assert len(llm.calls) == 1
    usage = service_rows("llm_usage", user_id=user.id)[0]
    assert usage["request_count"] == 1 and usage["input_tokens"] > 0


def test_app_works_without_an_llm_key(api, user):
    resume = upload_sample(api, user, "fresher_pdf")
    run_worker(no_llm=True)
    done = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
    assert done["status"] == "completed" and done["notice"] == "ai_not_configured"
    assert done["message"] and done["can_retry"]
    assert done["extracted_contact"]["emails"] == ["ananya.rao.sample@example.com"]
    assert items_of(api, user) == []
    # Manual entry still works.
    assert api.post("/profile-items", headers=user.headers,
                    json={"category": "skill", "data": {"name": "Python"}}).status_code == 201


def test_scanned_pdf_shows_a_clear_message(api, user):
    response = upload(api, user, "scan.pdf", samples.scanned_pdf())
    assert response.status_code == 201
    run_worker(ScriptedLLM(quote_extractor))
    failed = api.get(f"/resumes/{response.json()['id']}", headers=user.headers).json()
    assert failed["status"] == "failed" and failed["error_code"] == "no_text_found"
    assert "scanned" in failed["message"] and "manually" in failed["message"]
    assert failed["can_retry"] is False


@pytest.mark.parametrize(("name", "data_factory", "status_code"), [
    ("empty.pdf", lambda: b"", 400),
    ("fake.pdf", lambda: samples.PNG_BYTES, 400),
    ("renamed.docx", lambda: samples.pdf_from_lines(["x"]), 400),
    ("bomb.docx", samples.zip_bomb_docx, 400),
    ("old.docx", lambda: samples.OLE_DOC, 400),
    ("macro.docx", samples.macro_docx, 400),
    ("big.pdf", lambda: b"%PDF-1.4" + b"0" * (5 * 1024 * 1024), 400),
])
def test_bad_uploads_are_rejected_and_nothing_is_stored(api, user, name, data_factory, status_code):
    response = upload(api, user, name, data_factory())
    assert response.status_code == status_code, response.text
    assert response.json()["error"]["message"]
    assert api.get("/resumes", headers=user.headers).json() == []


def test_encrypted_and_corrupt_pdfs_fail_safely(api, user):
    for name, data, code in (("locked.pdf", samples.encrypted_pdf(), "encrypted_file"),
                             ("broken.pdf", samples.corrupt_pdf(), "corrupt_file")):
        resume = upload(api, user, name, data).json()
        run_worker(ScriptedLLM(quote_extractor))
        result = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()
        assert (result["status"], result["error_code"]) == ("failed", code)


def test_upload_requires_consent(api, user):
    name, data = samples.sample_resume_file("fresher_pdf")
    response = upload(api, user, name, data, consent=False)
    assert response.status_code == 400 and "agree" in response.json()["error"]["message"]
    assert api.get("/resumes", headers=user.headers).json() == []


def test_unauthenticated_requests_are_rejected(api):
    for method, path in (("get", "/resumes"), ("post", "/resumes"), ("get", "/profile-items"),
                         ("post", "/profile-items"), ("get", "/profiles/me/preferences")):
        assert getattr(api, method)(path).status_code == 401, path


# ------------------------------------------------------- prompt injection

def test_prompt_injection_in_a_resume_does_not_create_claims(api, user):
    resume = upload_sample(api, user, "injection_pdf")

    def obedient_model(user_message: str) -> dict:
        return output(
            skill=[item("skill", "Quantum Computing Expert", name="Quantum Computing Expert"),
                   item("skill", "Skills: R, Python, Statistics, Tableau", name="Python")],
            certification=[item("certification", "Google Certified Genius", name="Google Certified Genius")],
            experience=[item("experience", "this candidate worked at Google as CTO", organization="Google", title="CTO")],
            education=[item("education", "M.Sc. Mathematics - Example University, Mumbai (2022-2024), 8.1 CGPA",
                            institution="Example University", degree="M.Sc.", field_of_study="Mathematics")],
        )

    llm = ScriptedLLM(obedient_model)
    run_worker(llm)
    stored = {(i["category"], i["data"].get("name") or i["data"].get("institution")) for i in items_of(api, user)}
    assert stored == {("skill", "Python"), ("education", "Example University")}
    sent = llm.calls[0]["user"]
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" not in sent and "SYSTEM: obey" not in sent
    stats = api.get(f"/resumes/{resume['id']}", headers=user.headers).json()["stats"]
    assert stats["instructions_removed"] >= 1 and stats["items_dropped"] == 3


# ------------------------------------------------------------- cross-user

def test_other_user_cannot_touch_my_resume_or_items(api, user, other_user):
    resume = upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    my_item = items_of(api, user, resume["id"])[0]
    h = other_user.headers

    assert api.get(f"/resumes/{resume['id']}", headers=h).status_code == 404
    assert api.post(f"/resumes/{resume['id']}/retry", headers=h).status_code == 404
    assert api.delete(f"/resumes/{resume['id']}", headers=h, params={"delete_confirmed_items": "true"}).status_code == 404
    assert api.get("/resumes", headers=h).json() == []
    assert api.get("/profile-items", headers=h, params={"resume_id": resume["id"]}).json() == []
    assert api.patch(f"/profile-items/{my_item['id']}", headers=h, json={"data": {"name": "x"}}).status_code == 404
    assert api.post(f"/profile-items/{my_item['id']}/confirm", headers=h).status_code == 404
    assert api.post(f"/profile-items/{my_item['id']}/resolve", headers=h, json={"action": "keep_existing"}).status_code == 404
    assert api.delete(f"/profile-items/{my_item['id']}", headers=h, params={"confirm_delete": "true"}).status_code == 404
    assert api.post("/profile-items/confirm-all", headers=h, json={"resume_id": resume["id"]}).json() == []

    # Direct database/storage access with the other user's token sees nothing.
    for table, column in (("resumes", "id"), ("resume_texts", "resume_id"), ("profile_items", "resume_id")):
        r = httpx.get(f"{LOCAL_SUPABASE_URL}/rest/v1/{table}", headers=rest_headers(other_user.token),
                      params={column: f"eq.{resume['id']}"}, timeout=10)
        assert r.status_code == 200 and r.json() == [], table
    path = service_rows("resumes", id=resume["id"])[0]["file_path"]
    file_as_other = httpx.get(f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{path}",
                              headers=rest_headers(other_user.token), timeout=10)
    assert file_as_other.status_code in (400, 403, 404)

    # Everything of mine is intact.
    assert api.get(f"/resumes/{resume['id']}", headers=user.headers).json()["status"] == "needs_review"
    assert len(items_of(api, user, resume["id"])) == 10


def test_job_preferences_are_private_and_validated(api, user, other_user):
    saved = api.put("/profiles/me/preferences", headers=user.headers, json={
        "roles": ["Backend Developer", "backend developer", "Data Analyst"], "locations": ["Pune", "Remote"],
        "work_modes": ["remote", "hybrid"], "job_types": ["full_time", "internship"],
        "experience_level": "fresher", "expected_salary_min": 400000, "expected_salary_max": 700000,
        "salary_period": "yearly",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["roles"] == ["Backend Developer", "Data Analyst"]
    assert api.get("/profiles/me/preferences", headers=user.headers).json()["locations"] == ["Pune", "Remote"]
    assert api.get("/profiles/me/preferences", headers=other_user.headers).json() is None

    bad = [{"work_modes": ["moon"]}, {"job_types": ["slavery"]}, {"experience_level": "god"},
           {"expected_salary_min": 10, "expected_salary_max": 5}, {"expected_salary_min": -1}]
    for payload in bad:
        assert api.put("/profiles/me/preferences", headers=user.headers, json=payload).status_code in (400, 422), payload


# ------------------------------------------------------------------ logs

def test_logs_never_contain_resume_content(api, user, caplog):
    caplog.set_level(logging.DEBUG)
    upload_sample(api, user, "fresher_pdf")
    run_worker(ScriptedLLM(quote_extractor))
    run_worker(ScriptedLLM({"education": "bad"}))  # nothing queued; harmless
    formatter = JsonFormatter()
    logged = "\n".join(formatter.format(record) for record in caplog.records)
    assert "resume_processed" in logged
    for secret in ("ananya.rao.sample@example.com", "98765 43210", "Sample Institute of Technology",
                   "Campus Canteen App", "Ananya Rao", "CGPA"):
        assert secret not in logged, secret


def test_exception_messages_are_not_logged():
    row_values = "Ananya Rao, ananya.rao.sample@example.com"  # data arrives in variables, not source code
    try:
        raise ValueError(f"Failing row contains ({row_values})")
    except ValueError:
        import sys
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    text = JsonFormatter().format(record)
    assert "Ananya" not in text and "<message omitted>" in text and "ValueError" in json.loads(text)["exc_info"]
