"""The assistant against LOCAL Supabase: tools read only this user's data, a
change waits for the button, pressing twice does it once, history is private
and can be deleted, and the message limit is real.

Skipped (not passed) when the test Supabase stack is not running."""

import json
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.chat import tools as tool_registry
from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.llm.provider import LLMResult
from app.main import app
from tests.local_supabase import SKIP_REASON, create_user, delete_user, local_supabase_available

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)


@pytest.fixture
def ns():
    return f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture
def settings(ns):
    return Settings(_env_file=None, usage_namespace=ns)


@pytest.fixture
def db(ns):
    client = get_service_client()
    made: dict[str, list[str]] = {"jobs": [], "companies": []}
    yield client, made
    if made["jobs"]:
        client.table("applications").delete().in_("job_id", made["jobs"]).execute()
        client.table("job_matches").delete().in_("job_id", made["jobs"]).execute()
        client.table("jobs").delete().in_("id", made["jobs"]).execute()
    for company_id in made["companies"]:
        client.table("company_contacts").delete().eq("company_id", company_id).execute()
        client.table("companies").delete().eq("id", company_id).execute()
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
    row = {"source": "greenhouse", "external_id": f"chat-{uuid.uuid4().hex[:10]}",
           "title": "AI Intern", "company_name": "Testco", "status": "open", "cities": ["pune"],
           "location": "Pune, India", "location_confirmed": True, "experience_level": "internship",
           "experience_evidence": "Freshers welcome",
           "description": "Must have Python and Machine Learning. Freshers welcome.",
           "apply_url": "https://testco.test/apply", "role_family": "ai_ml"}
    row.update(over)
    created = client.table("jobs").insert(row).execute().data[0]
    made["jobs"].append(created["id"])
    return created


class Model:
    model = "fake-chat"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def complete_tools(self, *, system, messages, tools, max_output_tokens):
        self.calls.append(messages)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return answer


def say(text):
    return LLMResult(content={}, meta={"content": text}, model="fake-chat",
                     input_tokens=80, output_tokens=15)


def call(name, **args):
    return LLMResult(content={}, meta={"content": ""},
                     tool_calls=[{"name": name, "arguments": json.dumps(args)}],
                     model="fake-chat", input_tokens=80, output_tokens=15)


def _use(monkeypatch, *answers):
    model = Model(*answers)
    monkeypatch.setattr("app.chat.router.get_llm_provider", lambda *_: model)
    return model


# ----------------------------------------------------- reading real rows
def test_a_job_search_returns_real_rows_as_cards(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made, title=f"AI Intern {uuid.uuid4().hex[:6]}")
    _use(monkeypatch, call("search_jobs", query=job["title"]), say("Found it."))

    sent = api.post("/chat/messages", headers=headers, json={"message": "find ai internships in pune"})
    assert sent.status_code == 200, sent.text
    body = sent.json()
    tool_messages = [m for m in body["messages"] if m["role"] == "tool"]
    assert tool_messages, "the tool result is saved"
    cards = tool_messages[0]["cards"]
    assert any(c["type"] == "job" and c["id"] == job["id"] for c in cards)
    # The card carries database values, not words from the model.
    card = next(c for c in cards if c["id"] == job["id"])
    assert card["title"] == job["title"] and card["company_name"] == "Testco"
    assert body["pending"] is None


def test_a_search_that_finds_nothing_says_so(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _use(monkeypatch, call("search_jobs", query="zzzz-no-such-role-zzzz"), say("Nothing found."))
    body = api.post("/chat/messages", headers=headers,
                    json={"message": "find zzzz jobs"}).json()
    tool_messages = [m for m in body["messages"] if m["role"] == "tool"]
    assert tool_messages and tool_messages[0]["cards"] == []
    assert "nothing was found" in tool_messages[0]["content"].lower()


def test_tools_only_ever_read_this_users_own_data(db, settings, api, users, monkeypatch):
    client, made = db
    (a_id, a), (b_id, b) = users
    job = _job(client, made)
    client.table("applications").insert({
        "user_id": b_id, "job_id": job["id"], "status": "applied", "job_title": job["title"],
        "company_name": "Testco", "job_snapshot": {"title": job["title"]}}).execute()

    _use(monkeypatch, call("show_applications", pending_only=True), say("Here you are."))
    body = api.post("/chat/messages", headers=a, json={"message": "show my applications"}).json()
    tool_messages = [m for m in body["messages"] if m["role"] == "tool"]
    assert tool_messages[0]["cards"] == [], "A must not see B's applications"
    assert "no applications" in tool_messages[0]["content"].lower()


def test_companies_with_an_official_hiring_address(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    company = client.table("companies").insert({
        "name": f"Baner Softworks {uuid.uuid4().hex[:5]}", "domain": f"baner-{uuid.uuid4().hex[:6]}.test",
        "city": "Pune", "area": "Baner", "industry": "Software development", "status": "verified",
        "company_type": "employer", "size_range": "11-50", "size_verified": True,
        "size_evidence": "11-50 employees, from the company's own About page",
        "size_source_url": "https://baner.test/about"}).execute().data[0]
    made["companies"].append(company["id"])
    client.table("company_contacts").insert({
        "company_id": company["id"], "contact_type": "email", "purpose": "hiring",
        "value": "careers@baner.test", "source_url": "https://baner.test/careers"}).execute()
    other = client.table("companies").insert({
        "name": f"No Contact Co {uuid.uuid4().hex[:5]}", "domain": f"nc-{uuid.uuid4().hex[:6]}.test",
        "city": "Pune", "area": "Baner", "status": "verified", "company_type": "employer"}).execute().data[0]
    made["companies"].append(other["id"])

    _use(monkeypatch, call("find_companies", area="Baner", with_hr_email=True, size="small"),
         say("Here they are."))
    body = api.post("/chat/messages", headers=headers,
                    json={"message": "find small software companies in Baner with HR email"}).json()
    cards = [m for m in body["messages"] if m["role"] == "tool"][0]["cards"]
    names = {c["name"] for c in cards}
    assert company["name"] in names
    assert other["name"] not in names, "a company without a hiring address is left out"
    found = next(c for c in cards if c["name"] == company["name"])
    assert any(x["value"] == "careers@baner.test" and x["source_url"] for x in found["contacts"])


# ------------------------------------------------------ confirmation
def test_a_change_waits_for_the_button(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    _use(monkeypatch, call("update_application", job_id=job["id"], status="applied"))

    body = api.post("/chat/messages", headers=headers,
                    json={"message": f"mark {job['title']} as applied"}).json()
    pending = body["pending"]
    assert pending and pending["tool_name"] == "update_application"
    assert "applied" in pending["summary"]
    # Nothing has happened yet.
    assert client.table("applications").select("id").eq("user_id", user_id).execute().data == []

    done = api.post(f"/chat/actions/{pending['id']}/confirm", headers=headers)
    assert done.status_code == 200
    rows = client.table("applications").select("status,job_id").eq("user_id", user_id).execute().data
    assert rows and rows[0]["status"] == "applied" and rows[0]["job_id"] == job["id"]


def test_pressing_confirm_twice_does_it_once(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    _use(monkeypatch, call("update_application", job_id=job["id"], status="saved"))
    pending = api.post("/chat/messages", headers=headers,
                       json={"message": "track it"}).json()["pending"]

    first = api.post(f"/chat/actions/{pending['id']}/confirm", headers=headers)
    second = api.post(f"/chat/actions/{pending['id']}/confirm", headers=headers)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["stopped"] == "already_done"
    rows = client.table("applications").select("id").eq("user_id", user_id).execute().data
    assert len(rows) == 1, "only one application, however many times the button is pressed"


def test_another_user_cannot_confirm_my_action(db, settings, api, users, monkeypatch):
    client, made = db
    (a_id, a), (b_id, b) = users
    job = _job(client, made)
    _use(monkeypatch, call("update_application", job_id=job["id"], status="applied"))
    pending = api.post("/chat/messages", headers=a, json={"message": "mark applied"}).json()["pending"]

    assert api.post(f"/chat/actions/{pending['id']}/confirm", headers=b).status_code == 404
    assert api.post(f"/chat/actions/{pending['id']}/confirm").status_code == 401
    assert client.table("applications").select("id").eq("user_id", a_id).execute().data == []
    assert client.table("applications").select("id").eq("user_id", b_id).execute().data == []


def test_a_cancelled_action_never_runs(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    _use(monkeypatch, call("update_application", job_id=job["id"], status="applied"))
    pending = api.post("/chat/messages", headers=headers, json={"message": "mark applied"}).json()["pending"]

    assert api.post(f"/chat/actions/{pending['id']}/cancel", headers=headers).status_code == 204
    after = api.post(f"/chat/actions/{pending['id']}/confirm", headers=headers)
    assert after.json()["stopped"] == "already_done"
    assert client.table("applications").select("id").eq("user_id", user_id).execute().data == []


# ------------------------------------------------------------ history
def test_chats_are_private_and_can_be_deleted(db, settings, api, users, monkeypatch):
    client, made = db
    (a_id, a), (b_id, b) = users
    _use(monkeypatch, say("Hello."))
    first = api.post("/chat/messages", headers=a, json={"message": "hello"}).json()
    second = api.post("/chat/messages", headers=a, json={"message": "hello again"}).json()
    chat_id = first["chat_id"]

    assert len(api.get("/chat/chats", headers=a).json()) == 2
    assert api.get("/chat/chats", headers=b).json() == []
    assert api.get(f"/chat/chats/{chat_id}", headers=b).status_code == 404
    assert api.delete(f"/chat/chats/{chat_id}", headers=b).status_code == 404
    assert api.get("/chat/chats").status_code == 401

    assert api.delete(f"/chat/chats/{chat_id}", headers=a).status_code == 204
    assert len(api.get("/chat/chats", headers=a).json()) == 1
    assert client.table("chat_messages").select("id").eq("chat_id", chat_id).execute().data == []

    assert api.delete("/chat/chats", headers=a).status_code == 204
    assert api.get("/chat/chats", headers=a).json() == []
    assert client.table("chat_messages").select("id").eq("user_id", a_id).execute().data == []
    assert second["chat_id"]


def test_a_chat_goes_when_the_account_goes(db, settings, api, monkeypatch):
    client, made = db
    user_id, token = create_user()
    _use(monkeypatch, say("Hello."))
    api.post("/chat/messages", headers={"Authorization": f"Bearer {token}"}, json={"message": "hi"})
    assert client.table("chats").select("id").eq("user_id", user_id).execute().data

    delete_user(user_id)
    assert client.table("chats").select("id").eq("user_id", user_id).execute().data == []
    assert client.table("chat_messages").select("id").eq("user_id", user_id).execute().data == []


# ------------------------------------------------------------- limits
def test_the_daily_message_limit_is_real(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    _use(monkeypatch, say("Hello."))
    small = Settings(_env_file=None, usage_namespace=settings.usage_namespace,
                     chat_messages_per_user_per_day=2)
    monkeypatch.setattr("app.chat.router.get_settings", lambda: small)

    assert api.post("/chat/messages", headers=headers, json={"message": "one"}).status_code == 200
    assert api.post("/chat/messages", headers=headers, json={"message": "two"}).status_code == 200
    refused = api.post("/chat/messages", headers=headers, json={"message": "three"})
    assert refused.status_code == 429
    assert "rest of the app still works" in refused.json()["error"]["message"]


def test_a_message_that_is_too_long_is_refused(db, settings, api, users):
    (user_id, headers), _ = users
    assert api.post("/chat/messages", headers=headers,
                    json={"message": "x" * 1001}).status_code == 422
    assert api.post("/chat/messages", headers=headers, json={"message": ""}).status_code == 422


def test_the_app_still_answers_when_the_assistant_is_off(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    monkeypatch.setattr("app.chat.router.get_llm_provider", lambda *_: None)
    body = api.post("/chat/messages", headers=headers, json={"message": "hello"}).json()
    assert body["stopped"] == "ai_not_configured"
    assert "pages all work" in body["reply"]
    # And the rest of the app is unaffected.
    assert api.get("/jobs", headers=headers, params={"limit": 1}).status_code == 200
    assert api.get("/applications/summary", headers=headers).status_code == 200


def test_the_streaming_route_sends_the_same_steps(db, settings, api, users, monkeypatch):
    client, made = db
    (user_id, headers), _ = users
    # A title nothing else shares, so the search can only find this one.
    job = _job(client, made, title=f"Zephyr Intern {uuid.uuid4().hex[:8]}")
    _use(monkeypatch, call("search_jobs", query=job["title"]), say("Found it."))

    with api.stream("POST", "/chat/messages/stream", headers=headers,
                    json={"message": "find it"}) as response:
        assert response.status_code == 200
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]
    kinds = [e["event"] for e in events]
    assert kinds[0] == "started" and kinds[-1] == "done"
    tool_steps = [e for e in events if e["event"] == "step" and e["message"]["role"] == "tool"]
    assert tool_steps and any(c["id"] == job["id"] for c in tool_steps[0]["message"]["cards"])
