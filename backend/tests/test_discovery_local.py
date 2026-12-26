"""Company discovery against LOCAL Supabase, with a fake search provider, the
saved fixture websites and a fake LLM: what is saved, duplicates, daily
limits, weekly rechecks, the background worker (status, retry, stuck runs),
the Companies API and row-level security.

Skipped (not passed) when local Supabase is not running. Usage counters are
kept under a test-only namespace and every row a test creates is removed."""

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

import app.core.security as security
import app.discovery.router as discovery_router
from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.discovery import service, worker
from app.main import app
from app.search.provider import SearchError, SearchResult
from tests.fake_llm import ScriptedLLM
from tests.fake_web import FakeWeb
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

TEST_DOMAINS = ["brightloop.test", "quietgears.test", "farcity.test", "injectco.test", "captcha.test"]
SEARCH_RESULTS = [
    "https://www.naukri.com/brightloop-software-jobs", "https://www.justdial.com/Pune/Brightloop",
    "https://brightloop.test/", "https://www.brightloop.test/about-us", "https://quietgears.test/contact-us",
    "https://farcity.test/", "https://captcha.test/", "https://www.linkedin.com/company/quietgears",
]


class FakeSearch:
    name = "fake"

    def __init__(self, urls=SEARCH_RESULTS, error: SearchError | None = None) -> None:
        self.urls = list(urls)
        self.error = error
        self.queries: list[str] = []

    def search(self, query, *, max_results, include_domains=None, exclude_domains=None):
        self.queries.append(query)
        if self.error:
            raise self.error
        return [SearchResult(u, "") for u in self.urls][:max_results]


def company_llm(industry="saas"):
    return ScriptedLLM(lambda user: {"industry": industry, "size_range": "", "size_evidence": "",
                                     "description": "Builds software products for its customers."})


class FakeServices(worker.Services):
    def __init__(self, settings, web, search, llm=None):
        super().__init__(settings)
        self.web, self._search, self._llm = web, search, llm

    def search(self):
        return self._search

    def llm(self):
        return self._llm

    def fetcher(self):
        return self.web.fetcher(self.settings)


@pytest.fixture
def ns():
    return f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture
def settings(ns):
    return Settings(_env_file=None, usage_namespace=ns, crawler_min_delay_seconds=0.0,
                    discovery_searches_per_run=3, search_results_per_query=10)


@pytest.fixture
def db(ns):
    client = get_service_client()
    created_runs: list[str] = []
    searches: list[FakeSearch] = []
    yield client, created_runs, searches
    for domain in TEST_DOMAINS:
        client.table("companies").delete().eq("domain", domain).execute()
    client.table("discovery_queries").delete().like("query", f"{ns}%").execute()
    client.table("service_usage").delete().like("kind", f"{ns}%").execute()
    if created_runs:
        client.table("discovery_runs").delete().in_("id", created_runs).execute()


def _company(client, domain):
    rows = client.table("companies").select("*").eq("domain", domain).execute().data
    return rows[0] if rows else None


def _contacts(client, company_id):
    return client.table("company_contacts").select("*").eq("company_id", company_id).execute().data


def _discover(client, settings, web, search, searches, llm=None, run=None):
    searches.append(search)
    run = run or {"areas": ["Baner"], "industries": ["software"], "sizes": ["small"]}
    return service.run_discovery(client, settings, run, search, web.fetcher(settings), llm)


# ------------------------------------------------------------- discovery
def test_discovery_saves_verified_pune_companies_with_published_contacts(db, settings):
    client, _, searches = db
    web, search, llm = FakeWeb(), FakeSearch(), company_llm()
    stats = _discover(client, settings, web, search, searches, llm)

    assert search.queries == ["small software development company in Baner Pune office"]
    assert stats.searches_used == 1 and stats.sites_checked == 4
    assert (stats.companies_found, stats.companies_new) == (2, 2)

    bright = _company(client, "brightloop.test")
    assert bright["status"] == "verified" and bright["name"] == "Brightloop Software"
    assert (bright["city"], bright["area"], bright["industry"], bright["industry_source"]) == ("Pune", "Baner", "saas", "ai")
    assert bright["size_verified"] and bright["size_range"] == "11-50"
    assert bright["size_source_url"] == "https://brightloop.test/about-us"
    assert bright["pune_evidence_url"] == "https://brightloop.test/contact"
    assert bright["careers_url"] == "https://brightloop.test/careers"
    assert bright["last_verified_at"] and bright["next_check_at"]
    contacts = {(c["contact_type"], c["purpose"], c["value"], c["contact_name"], c["source_url"])
                for c in _contacts(client, bright["id"])}
    assert contacts == {
        ("email", "hiring", "careers@brightloop.test", "Neha Joshi", "https://brightloop.test/careers"),
        ("email", "general", "info@brightloop.test", None, "https://brightloop.test/contact"),
        ("phone", "general", "+912067123456", None, "https://brightloop.test/contact"),
        ("contact_form", "general", "https://brightloop.test/contact", None, "https://brightloop.test/contact"),
    }
    assert all(c["last_verified_at"] for c in _contacts(client, bright["id"]))

    quiet = _company(client, "quietgears.test")
    assert quiet["status"] == "verified" and quiet["area"] == "Hinjewadi"
    assert not quiet["size_verified"] and quiet["size_range"] is None  # size not confirmed
    assert [(c["contact_type"], c["value"]) for c in _contacts(client, quiet["id"])] == \
        [("contact_form", "https://quietgears.test/contact-us")]

    far = _company(client, "farcity.test")
    assert far["status"] == "rejected" and far["status_reason"] == "pune_not_confirmed"
    assert _contacts(client, far["id"]) == []
    assert _company(client, "captcha.test")["status"] == "failed"
    # Portals, directories and social media never become companies.
    for domain in ("naukri.com", "justdial.com", "linkedin.com"):
        assert _company(client, domain) is None
    # Nothing from the search results is stored except the query that ran.
    saved_query = client.table("discovery_queries").select("*") \
        .eq("query", service.query_key(settings, search.queries[0])).execute().data[0]
    assert set(saved_query) == {"query", "last_run_at", "results", "new_sites"}


def test_duplicates_are_removed_and_a_new_run_uses_new_searches(db, settings):
    client, _, searches = db
    _discover(client, settings, FakeWeb(), FakeSearch(), searches, company_llm())
    web2, search2 = FakeWeb(), FakeSearch(urls=SEARCH_RESULTS + ["https://brightloop.test/contact"])
    stats = _discover(client, settings, web2, search2, searches, company_llm(),
                      run={"areas": ["Baner"], "industries": ["software"], "sizes": ["small", "startup"]})
    # The search from the first run is in its cooldown; only the new one ran.
    assert search2.queries == ["startup software development company in Baner Pune office"]
    # Recently checked companies are counted but not read again, and never duplicated.
    assert stats.sites_checked == 0 and stats.companies_found == 2 and stats.companies_new == 0
    assert not any("brightloop.test" in u for u in web2.urls())
    assert len(client.table("companies").select("id").eq("domain", "brightloop.test").execute().data) == 1


def test_daily_search_limit_stops_a_run(db, settings):
    client, _, searches = db
    limited = settings.model_copy(update={"discovery_daily_search_limit": 1})
    search = FakeSearch(urls=[])
    stats = _discover(client, limited, FakeWeb(), search, searches, None,
                      run={"areas": ["Baner", "Wakad"], "industries": ["fintech"], "sizes": ["small"]})
    assert stats.searches_used == 1 and len(search.queries) == 1
    assert stats.limit_hit == "daily_search_limit_reached"
    usage = client.table("service_usage").select("*").eq("kind", f"{settings.usage_namespace}search_credits").execute().data
    assert float(usage[0]["amount"]) == 1


@pytest.mark.parametrize("update, expected", [
    ({"discovery_daily_llm_token_limit": 10}, "daily_llm_limit_reached"),
    ({"llm_input_cost_per_mtok": 0.15, "llm_output_cost_per_mtok": 0.6, "discovery_daily_llm_cost_limit_usd": 0.0000001},
     "daily_llm_cost_limit_reached"),
])
def test_llm_limits_skip_the_ai_but_still_save_companies(db, settings, update, expected):
    client, _, searches = db
    llm = company_llm()
    stats = _discover(client, settings.model_copy(update=update), FakeWeb(), FakeSearch(), searches, llm)
    assert llm.calls == [] and stats.limit_hit == expected
    bright = _company(client, "brightloop.test")
    assert bright["status"] == "verified" and bright["industry"] is None and bright["size_range"] == "11-50"


def test_discovery_cannot_spend_the_user_ai_budget(db, settings):
    """Background work has its own budget: an exhausted user budget must not
    stop discovery, and discovery must not draw the user's budget down."""
    client, _, searches = db
    # No user budget left at all, but discovery's own budget is untouched.
    starved = settings.model_copy(update={"user_daily_llm_token_limit": 0, "user_daily_llm_cost_limit_usd": 0.0})
    llm = company_llm()
    stats = _discover(client, starved, FakeWeb(), FakeSearch(), searches, llm)
    assert stats.limit_hit is None and llm.calls, "discovery was blocked by the user budget"

    usage = client.table("service_usage").select("kind,amount").like("kind", f"{settings.usage_namespace}%").execute().data
    spent = {row["kind"].split(":")[-1]: float(row["amount"]) for row in usage if "llm_tokens" in row["kind"]}
    assert spent.get("discovery", 0) > 0, "discovery budget was not charged"
    assert "user" not in spent, "background work charged the user budget"


def test_search_failure_that_cannot_recover_stops_the_run(db, settings):
    client, _, searches = db
    with pytest.raises(SearchError):
        _discover(client, settings, FakeWeb(), FakeSearch(error=SearchError("search_auth_failed")), searches)
    stats = _discover(client, settings, FakeWeb(), FakeSearch(error=SearchError("search_unavailable")), searches,
                      run={"areas": ["Kharadi"], "industries": ["edtech"], "sizes": ["medium"]})
    assert stats.errors == ["search_unavailable"] and stats.companies_found == 0


# --------------------------------------------------------------- recheck
def test_weekly_recheck_mirrors_the_site_and_hides_dead_sites(db, settings):
    client, _, searches = db
    _discover(client, settings, FakeWeb(), FakeSearch(), searches, company_llm())
    bright = _company(client, "brightloop.test")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    client.table("companies").update({"next_check_at": past}).eq("id", bright["id"]).execute()

    # The general email was removed from the site: it disappears here too.
    web = FakeWeb()
    contact = (web_root := __import__("tests.fake_web", fromlist=["FIXTURES"]).FIXTURES) / "brightloop.test" / "contact.html"
    web.route("https://brightloop.test/contact", httpx.Response(
        200, text=contact.read_text(encoding="utf-8").replace("info@brightloop.test", ""),
        headers={"content-type": "text/html"}))
    assert web_root
    services = FakeServices(settings.model_copy(update={"company_recheck_batch": 50}), web, None, company_llm())
    assert worker.process_rechecks(client, services.settings, services)
    values = {c["value"] for c in _contacts(client, bright["id"])}
    assert "info@brightloop.test" not in values and "careers@brightloop.test" in values
    rechecked = _company(client, "brightloop.test")
    assert rechecked["next_check_at"] > past and rechecked["status"] == "verified"

    # Site down: kept for two failed checks, hidden after the third.
    down = FakeWeb()
    down.route("https://brightloop.test/robots.txt", httpx.Response(503))
    stats = service.RunStats()
    for expected in ("verified", "verified", "failed"):
        current = _company(client, "brightloop.test")
        service.check_company(client, settings, "brightloop.test", down.fetcher(settings), None, stats, existing=current)
        assert _company(client, "brightloop.test")["status"] == expected
    assert {c["value"] for c in _contacts(client, bright["id"])} == values  # last verified contacts kept


# ---------------------------------------------------------------- worker
def test_worker_runs_status_retry_and_stuck_runs(db, settings):
    client, created, searches = db
    user_id, _ = create_user()
    try:
        run = client.table("discovery_runs").insert({"user_id": user_id, "areas": ["Baner"], "industries": ["software"],
                                                     "sizes": ["small"]}).execute().data[0]
        created.append(run["id"])
        search = FakeSearch()
        searches.append(search)
        services = FakeServices(settings, FakeWeb(), search, company_llm())
        assert worker.process_next_run(client, settings, services)
        done = client.table("discovery_runs").select("*").eq("id", run["id"]).execute().data[0]
        assert done["status"] == "completed" and done["companies_found"] == 2 and done["searches_used"] == 1
        assert done["attempts"] == 1 and done["finished_at"]

        failing = client.table("discovery_runs").insert({"user_id": user_id, "areas": ["Wakad"]}).execute().data[0]
        created.append(failing["id"])
        bad = FakeServices(settings, FakeWeb(), FakeSearch(error=SearchError("search_limit_reached")))
        searches.append(bad._search)
        assert worker.process_next_run(client, settings, bad)
        failed = client.table("discovery_runs").select("*").eq("id", failing["id"]).execute().data[0]
        assert failed["status"] == "failed" and failed["error_code"] == "search_limit_reached"
        assert discovery_router.DiscoveryRun(**failed).can_retry

        # A run left "running" by a server restart is picked up again ...
        old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        stuck = client.table("discovery_runs").insert({"user_id": user_id, "areas": ["Kharadi"], "status": "running",
                                                       "attempts": 1, "started_at": old}).execute().data[0]
        created.append(stuck["id"])
        search3 = FakeSearch(urls=[])
        searches.append(search3)
        assert worker.process_next_run(client, settings, FakeServices(settings, FakeWeb(), search3))
        assert client.table("discovery_runs").select("status,attempts").eq("id", stuck["id"]).execute().data[0] == \
            {"status": "completed", "attempts": 2}
        # ... but not forever.
        dead = client.table("discovery_runs").insert({"user_id": user_id, "status": "running",
                                                      "attempts": settings.discovery_max_attempts,
                                                      "started_at": old}).execute().data[0]
        created.append(dead["id"])
        worker.process_next_run(client, settings, FakeServices(settings, FakeWeb(), FakeSearch(urls=[])))
        assert client.table("discovery_runs").select("status,error_code").eq("id", dead["id"]).execute().data[0] == \
            {"status": "failed", "error_code": "too_many_attempts"}
    finally:
        delete_user(user_id)


# ------------------------------------------------------------------- API
@pytest.fixture
def api(monkeypatch):
    app.dependency_overrides.clear()
    security._jwks_client = None
    with TestClient(app) as client:
        yield client


def test_companies_api_lists_only_verified_companies_with_filters(db, settings, api):
    client, _, searches = db
    _discover(client, settings, FakeWeb(), FakeSearch(), searches, company_llm())
    user_id, token = create_user()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        def domains(**params):
            res = api.get("/companies", headers=headers, params=params)
            assert res.status_code == 200, res.text
            return {c["domain"] for c in res.json() if c["domain"] in TEST_DOMAINS}

        assert domains() == {"brightloop.test", "quietgears.test"}  # rejected / failed hidden
        assert domains(area="Baner") == {"brightloop.test"}
        assert domains(area="Hinjewadi") == {"quietgears.test"}
        assert domains(size="small") == {"brightloop.test"}
        assert domains(size="unconfirmed") == {"quietgears.test"}
        assert domains(industry="saas") == {"brightloop.test", "quietgears.test"}
        assert domains(with_hr_email="true") == {"brightloop.test"}
        assert domains(city="Pune", q="bright") == {"brightloop.test"}

        card = next(c for c in api.get("/companies", headers=headers).json() if c["domain"] == "brightloop.test")
        assert card["hr_emails"] == ["careers@brightloop.test"] and card["size_label"] == "11-50 employees"
        assert card["contacts"][0]["purpose"] == "hiring" and card["contacts"][0]["source_url"]
        quiet = api.get(f"/companies/{_company(client, 'quietgears.test')['id']}", headers=headers).json()
        assert quiet["size_label"] == "Size not confirmed" and quiet["contact_form_url"]
        assert api.get(f"/companies/{_company(client, 'farcity.test')['id']}", headers=headers).status_code == 404
        filters = api.get("/companies/filters", headers=headers).json()
        assert {"Baner", "Hinjewadi"} <= set(filters["areas"])
        assert api.get("/companies").status_code == 401
    finally:
        delete_user(user_id)


def test_discovery_api_limits_and_privacy(db, settings, api, monkeypatch):
    client, created, _ = db
    a_id, a_token = create_user()
    b_id, b_token = create_user()
    a = {"Authorization": f"Bearer {a_token}"}
    b = {"Authorization": f"Bearer {b_token}"}
    try:
        # No search key: a clear message, nothing queued.
        res = api.post("/discovery/runs", headers=a, json={"areas": ["Baner"]})
        assert res.status_code == 503 and "not set up" in res.json()["error"]["message"]
        assert api.get("/discovery/options", headers=a).json()["search_available"] is False

        configured = Settings(_env_file=None, tavily_api_key="fake-key-for-test", discovery_user_runs_per_day=2)
        monkeypatch.setattr(discovery_router, "get_settings", lambda: configured)
        assert api.post("/discovery/runs", headers=a, json={"areas": ["Nowhere"]}).status_code == 422
        first = api.post("/discovery/runs", headers=a, json={"areas": ["Baner"], "sizes": ["small"]})
        assert first.status_code == 201, first.text
        created.append(first.json()["id"])
        assert api.post("/discovery/runs", headers=a, json={}).status_code == 409  # one at a time
        client.table("discovery_runs").update({"status": "failed", "error_code": "search_unavailable"}) \
            .eq("id", first.json()["id"]).execute()
        second = api.post("/discovery/runs", headers=a, json={})
        created.append(second.json()["id"])
        client.table("discovery_runs").update({"status": "completed"}).eq("id", second.json()["id"]).execute()
        limited = api.post("/discovery/runs", headers=a, json={})
        assert limited.status_code == 429 and "a day" in limited.json()["error"]["message"]

        # Runs are private; only failed runs can be retried, only by their owner.
        assert {r["id"] for r in api.get("/discovery/runs", headers=b).json()} == set()
        assert api.post(f"/discovery/runs/{first.json()['id']}/retry", headers=b).status_code == 404
        assert api.post(f"/discovery/runs/{second.json()['id']}/retry", headers=a).status_code == 409
        retried = api.post(f"/discovery/runs/{first.json()['id']}/retry", headers=a)
        assert retried.status_code == 200 and retried.json()["status"] == "queued"
    finally:
        delete_user(a_id)
        delete_user(b_id)


def test_row_level_security_for_discovery_tables(db, settings):
    client, created, searches = db
    _discover(client, settings, FakeWeb(), FakeSearch(), searches, company_llm())
    a_id, a_token = create_user()
    b_id, _ = create_user()
    try:
        b_run = client.table("discovery_runs").insert({"user_id": b_id}).execute().data[0]
        created.append(b_run["id"])
        h = rest_headers(a_token)
        rest = f"{LOCAL_SUPABASE_URL}/rest/v1"
        # Users cannot create or change runs, or see other users' runs.
        assert httpx.post(f"{rest}/discovery_runs", headers=h, json={"user_id": a_id}).status_code in (401, 403)
        assert httpx.get(f"{rest}/discovery_runs?id=eq.{b_run['id']}", headers=h).json() == []
        httpx.patch(f"{rest}/discovery_runs?id=eq.{b_run['id']}", headers=h, json={"status": "queued"})
        assert client.table("discovery_runs").select("status").eq("id", b_run["id"]).execute().data[0]["status"] == "queued"
        # Backend-only tables are invisible.
        for table in ("service_usage", "discovery_queries"):
            res = httpx.get(f"{rest}/{table}", headers=h)
            assert res.status_code in (401, 403) or res.json() == []
        # Companies and contacts are read-only shared data.
        bright = _company(client, "brightloop.test")
        assert httpx.get(f"{rest}/companies?id=eq.{bright['id']}", headers=h).json()[0]["domain"] == "brightloop.test"
        assert httpx.post(f"{rest}/company_contacts", headers=h, json={
            "company_id": bright["id"], "contact_type": "email", "value": "fake@evil.test",
            "source_url": "https://evil.test"}).status_code in (401, 403)
        httpx.patch(f"{rest}/companies?id=eq.{bright['id']}", headers=h, json={"status": "rejected"})
        assert _company(client, "brightloop.test")["status"] == "verified"
        # Internal functions cannot be called by users.
        for fn, args in (("usage_consume", {"p_kind": "x", "p_amount": 1, "p_limit": 5}),
                         ("claim_discovery_run", {"p_stale_seconds": 1, "p_max_attempts": 1}),
                         ("claim_company_rechecks", {"p_limit": 1, "p_stale_seconds": 1})):
            assert httpx.post(f"{rest}/rpc/{fn}", headers=h, json=args).status_code in (401, 403, 404)
        # Constraint: a name is only stored for a hiring contact.
        bad = httpx.post(f"{rest}/company_contacts", headers=service_headers(), json={
            "company_id": bright["id"], "contact_type": "email", "purpose": "general", "value": "x@brightloop.test",
            "contact_name": "Somebody", "source_url": "https://brightloop.test/contact"})
        assert bad.status_code == 400
    finally:
        delete_user(a_id)
        delete_user(b_id)
