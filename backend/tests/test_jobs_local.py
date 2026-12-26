"""Job collection and the Jobs API against LOCAL Supabase, with saved
fixtures for the job board APIs and careers pages: what is kept, duplicates,
closing only after a successful fetch, failed fetches, robots.txt, finding
boards (company sites and web search), daily refresh, filters, saved jobs,
private pasted jobs (never fetched) and row-level security.

Skipped (not passed) when local Supabase is not running."""

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.discovery import service
from app.jobs import collector
from app.main import app
from app.search.provider import SearchResult
from app.web.fetcher import Fetcher
from tests.fake_web import FakeWeb, fixture_json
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

GH = "https://boards-api.greenhouse.io/v1/boards/brightloopsample"
LEVER = "https://api.lever.co/v0/postings/quietgearssample?mode=json"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/injectcosample"
TEST_DOMAINS = ["brightloop.test", "quietgears.test", "jsonldjobs.test", "injectco.test", "farcity.test", "captcha.test"]
TEST_SLUGS = ["brightloopsample", "quietgearssample", "injectcosample", "https://jsonldjobs.test/careers",
              "https://quietgears.test/careers", "https://brightloop.test/careers", "websearchsample"]


def make_web() -> FakeWeb:
    web = FakeWeb()
    web.json(f"{GH}/jobs?content=true", fixture_json("greenhouse_brightloopsample.json"))
    web.json(GH, fixture_json("greenhouse_brightloopsample_board.json"))
    web.json(LEVER, fixture_json("lever_quietgearssample.json"))
    web.json(ASHBY, fixture_json("ashby_injectcosample.json"))
    return web


@pytest.fixture
def ns():
    return f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture
def settings(ns):
    return Settings(_env_file=None, usage_namespace=ns, crawler_min_delay_seconds=0.0)


@pytest.fixture
def db(ns):
    client = get_service_client()
    queries: list[str] = []
    yield client, queries
    boards = client.table("job_boards").select("id").in_("slug", TEST_SLUGS).execute().data or []
    ids = [b["id"] for b in boards]
    if ids:
        client.table("jobs").delete().in_("board_id", ids).execute()
        client.table("job_boards").delete().in_("id", ids).execute()
    for domain in TEST_DOMAINS:
        client.table("companies").delete().eq("domain", domain).execute()
    client.table("discovery_queries").delete().like("query", f"{ns}board:%").execute()
    client.table("service_usage").delete().like("kind", f"{ns}%").execute()


def _company(client, name="Brightloop Software", domain="brightloop.test", status="verified"):
    return client.table("companies").insert({"name": name, "domain": domain, "city": "Pune", "area": "Baner",
                                             "status": status}).execute().data[0]


def _board(client, ats, slug, company_id=None, found_via="company_site"):
    return collector.register_board(client, ats, slug, company_id=company_id, found_via=found_via)


def _jobs(client, board_id, status=None):
    query = client.table("jobs").select("*").eq("board_id", board_id)
    if status:
        query = query.eq("status", status)
    return {j["title"]: j for j in query.execute().data}


def _reload(client, board):
    return client.table("job_boards").select("*").eq("id", board["id"]).execute().data[0]


# ------------------------------------------------------------- collecting
def test_board_jobs_are_saved_in_one_format_and_filtered_by_place(db, settings):
    client, _ = db
    company = _company(client)
    board = _board(client, "greenhouse", "brightloopsample", company["id"])
    result = collector.refresh_board(client, settings, make_web().fetcher(settings), board)
    assert result.ok and (result.fetched, result.kept, result.new) == (6, 4, 4)

    jobs = _jobs(client, board["id"])
    assert set(jobs) == {"Software Engineer Intern", "Graduate Engineer Trainee", "Senior Backend Engineer", "Data Analyst"}
    intern = jobs["Software Engineer Intern"]
    assert (intern["source"], intern["external_id"], intern["status"]) == ("greenhouse", "brightloopsample:1001", "open")
    assert intern["cities"] == ["pune"] and intern["experience_level"] == "internship" and intern["experience_evidence"]
    assert intern["company_id"] == company["id"] and intern["company_name"] == "Brightloop Software"
    assert intern["apply_url"] == "https://job-boards.greenhouse.io/brightloopsample/jobs/1001"
    assert intern["owner_user_id"] is None and intern["last_checked_at"] and intern["first_seen_at"]
    assert jobs["Graduate Engineer Trainee"]["experience_level"] == "fresher"
    assert jobs["Senior Backend Engineer"]["cities"] == ["bengaluru"] and jobs["Senior Backend Engineer"]["experience_level"] is None
    assert jobs["Data Analyst"]["cities"] == ["remote_india"] and jobs["Data Analyst"]["is_remote"]

    saved = _reload(client, board)
    assert saved["jobs_open"] == 4 and saved["consecutive_failures"] == 0 and saved["board_name"] == "Brightloop Software"
    next_fetch = datetime.fromisoformat(saved["next_fetch_at"])
    assert timedelta(hours=23) < next_fetch - datetime.now(timezone.utc) <= timedelta(hours=24)

    # Daily refresh of the same board: no duplicates.
    again = collector.refresh_board(client, settings, make_web().fetcher(settings), _reload(client, board))
    assert (again.new, again.updated, again.closed) == (0, 4, 0)
    assert len(client.table("jobs").select("id").eq("board_id", board["id"]).execute().data) == 4


def test_lever_ashby_and_careers_page_jobs(db, settings):
    client, _ = db
    quiet = _company(client, "QuietGears Automation", "quietgears.test")
    lever = _board(client, "lever", "quietgearssample", quiet["id"])
    assert collector.refresh_board(client, settings, make_web().fetcher(settings), lever).ok
    lj = _jobs(client, lever["id"])
    assert set(lj) == {"Embedded Firmware Intern", "QA Engineer", "Support Engineer"}  # London dropped
    assert lj["Embedded Firmware Intern"]["experience_level"] == "internship"
    assert lj["QA Engineer"]["experience_level"] is None and lj["Support Engineer"]["cities"] == ["remote_india"]

    ashby = _board(client, "ashby", "injectcosample", found_via="web_search")
    assert collector.refresh_board(client, settings, make_web().fetcher(settings), ashby).ok
    aj = _jobs(client, ashby["id"])
    assert set(aj) == {"Firmware Engineer", "Graduate Software Engineer"}
    assert aj["Firmware Engineer"]["company_name"] == "Injectcosample" and aj["Firmware Engineer"]["experience_level"] is None
    assert sorted(aj["Graduate Software Engineer"]["cities"]) == ["bengaluru", "remote_india"]

    jsonld = _company(client, "JsonLd Jobs Sample", "jsonldjobs.test")
    careers = _board(client, "schema_org", "https://jsonldjobs.test/careers", jsonld["id"])
    assert collector.refresh_board(client, settings, make_web().fetcher(settings), careers).ok
    cj = _jobs(client, careers["id"])
    assert cj["Junior Web Developer"]["source"] == "schema_org" and cj["Junior Web Developer"]["cities"] == ["pune"]
    assert cj["Junior Web Developer"]["experience_level"] == "fresher"
    assert cj["Data Analyst"]["cities"] == ["remote_india"]


def test_the_same_job_from_two_boards_is_kept_once(db, settings):
    client, _ = db
    company = _company(client)
    gh = _board(client, "greenhouse", "brightloopsample", company["id"])
    collector.refresh_board(client, settings, make_web().fetcher(settings), gh)
    # The company's careers page lists "Data Analyst" (remote, India) too.
    careers = _board(client, "schema_org", "https://jsonldjobs.test/careers", company["id"])
    result = collector.refresh_board(client, settings, make_web().fetcher(settings), careers)
    assert result.duplicates_skipped == 1
    assert set(_jobs(client, careers["id"])) == {"Junior Web Developer"}
    open_analysts = client.table("jobs").select("id").eq("title", "Data Analyst").eq("company_id", company["id"]) \
        .eq("status", "open").execute().data
    assert len(open_analysts) == 1


def test_jobs_close_only_after_a_successful_fetch_no_longer_lists_them(db, settings):
    client, _ = db
    board = _board(client, "greenhouse", "brightloopsample", _company(client)["id"])
    collector.refresh_board(client, settings, make_web().fetcher(settings), board)

    # Failed fetches (server error, bad JSON, timeout, not found) close nothing.
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)
    for response, code in ((httpx.Response(500), "board_server_error"),
                           (httpx.Response(200, text="{oops", headers={"content-type": "application/json"}), "board_invalid_response"),
                           (timeout, "board_timeout"),
                           (httpx.Response(404, json={}), "board_not_found")):
        web = make_web()
        web.route(f"{GH}/jobs?content=true", response)
        result = collector.refresh_board(client, settings, web.fetcher(settings), _reload(client, board))
        assert not result.ok and result.error == code
        assert set(_jobs(client, board["id"], "open")) == {"Software Engineer Intern", "Graduate Engineer Trainee",
                                                           "Senior Backend Engineer", "Data Analyst"}
    failed = _reload(client, board)
    # Mixed failures: still active (only repeated "not found" drops a board).
    assert failed["consecutive_failures"] == 1 and failed["last_error"] == "board_not_found" and failed["status"] == "active"
    assert datetime.fromisoformat(failed["next_fetch_at"]) > datetime.now(timezone.utc)

    # A successful fetch without job 1002: that job closes; the others stay open.
    data = fixture_json("greenhouse_brightloopsample.json")
    data["jobs"] = [j for j in data["jobs"] if j["id"] != 1002]
    web = make_web()
    web.json(f"{GH}/jobs?content=true", data)
    result = collector.refresh_board(client, settings, web.fetcher(settings), _reload(client, board))
    assert result.ok and result.closed == 1
    closed = _jobs(client, board["id"])["Graduate Engineer Trainee"]
    assert closed["status"] == "closed" and closed["closed_at"]
    assert _reload(client, board)["consecutive_failures"] == 0
    # It comes back: open again, same row.
    collector.refresh_board(client, settings, make_web().fetcher(settings), _reload(client, board))
    reopened = _jobs(client, board["id"])["Graduate Engineer Trainee"]
    assert reopened["id"] == closed["id"] and reopened["status"] == "open" and reopened["closed_at"] is None


def test_gone_and_blocked_boards_stop_being_fetched(db, settings):
    client, _ = db
    board = _board(client, "lever", "quietgearssample")
    for _ in range(collector.NOT_FOUND_BEFORE_INVALID):
        web = FakeWeb()
        web.route(LEVER, httpx.Response(404, json={"ok": False, "error": "Document not found"}))
        collector.refresh_board(client, settings, web.fetcher(settings), _reload(client, board))
    assert _reload(client, board)["status"] == "invalid"

    # robots.txt disallows the careers page: never read, board blocked.
    company = _company(client, "QuietGears Automation", "quietgears.test")
    careers = _board(client, "schema_org", "https://quietgears.test/careers", company["id"])
    web = make_web()
    result = collector.refresh_board(client, settings, web.fetcher(settings), careers)
    assert not result.ok and result.error == "robots_disallowed"
    assert _reload(client, careers)["status"] == "blocked"
    assert "https://quietgears.test/careers" not in web.urls()


def test_due_boards_are_claimed_and_refreshed(db, settings):
    client, _ = db
    due = _board(client, "greenhouse", "brightloopsample", _company(client)["id"])
    later = _board(client, "lever", "quietgearssample")
    soon = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()
    client.table("job_boards").update({"next_fetch_at": soon}).eq("id", later["id"]).execute()
    # Park every other board this test does not own, so a real board in this
    # local database is never claimed (and never fetched from the fake web).
    mine = [due["id"], later["id"]]
    parked = [b for b in client.table("job_boards").select("id,next_fetch_at").execute().data
              if b["id"] not in mine]
    for board in parked:
        client.table("job_boards").update({"next_fetch_at": soon}).eq("id", board["id"]).execute()
    try:
        web = make_web()
        assert collector.refresh_due_boards(client, settings, web.fetcher(settings), limit=50)
        assert _reload(client, due)["last_success_at"] and _reload(client, later)["last_success_at"] is None
        assert not any("quietgearssample" in u for u in web.urls())
        assert not any("lever.co" in u for u in web.urls())
    finally:
        for board in parked:
            client.table("job_boards").update({"next_fetch_at": board["next_fetch_at"]}) \
                .eq("id", board["id"]).execute()


# ---------------------------------------------------------- finding boards
def test_boards_are_found_on_company_sites_during_discovery(db, settings):
    client, _ = db
    stats = service.RunStats()
    web = make_web()
    for domain in ("brightloop.test", "quietgears.test", "farcity.test"):
        service.check_company(client, settings, domain, web.fetcher(settings), None, stats,
                              on_saved=collector.register_boards_from_site)
    boards = {(b["ats_type"], b["slug"]): b for b in client.table("job_boards").select("*").in_("slug", TEST_SLUGS).execute().data}
    bright = client.table("companies").select("id").eq("domain", "brightloop.test").execute().data[0]
    assert boards[("greenhouse", "brightloopsample")]["company_id"] == bright["id"]
    assert boards[("greenhouse", "brightloopsample")]["found_via"] == "company_site"
    # No ATS link: the company's own careers page (schema.org only) is the board.
    assert ("schema_org", "https://quietgears.test/careers") in boards
    # A company without a confirmed Pune office gets no board.
    assert not any(b["company_id"] and b["slug"].startswith("https://farcity") for b in boards.values())


class BoardSearch:
    name = "fake"

    def __init__(self):
        self.calls: list[tuple[str, list[str] | None]] = []

    def search(self, query, *, max_results, include_domains=None, exclude_domains=None):
        self.calls.append((query, include_domains))
        return [SearchResult("https://job-boards.greenhouse.io/websearchsample/jobs/77", ""),
                SearchResult("https://www.naukri.com/some-job", ""),
                SearchResult("https://jobs.lever.co/quietgearssample/abc", "")]


def test_boards_are_found_by_web_search_with_limits_and_cooldown(db, settings):
    client, queries = db
    search = BoardSearch()
    stats = collector.CollectStats()
    collector.search_for_boards(client, settings, search, stats, max_searches=2)
    queries.extend(f"board:{ats}:{q}" for ats in collector.BOARD_SEARCH_DOMAINS for q in
                   [f"{r} {p}" for p in collector.BOARD_SEARCH_PLACES for r in collector.BOARD_SEARCH_ROLES])
    assert stats.searches_used == 2 and len(search.calls) == 2
    assert search.calls[0][1] == ["boards.greenhouse.io", "job-boards.greenhouse.io"]
    found = client.table("job_boards").select("*").eq("slug", "websearchsample").execute().data
    assert found and found[0]["found_via"] == "web_search" and found[0]["company_id"] is None
    # Lever results are only taken from Lever searches.
    assert not client.table("job_boards").select("id").eq("ats_type", "lever").eq("slug", "quietgearssample").execute().data

    # The same searches are not repeated within a week.
    again = BoardSearch()
    collector.search_for_boards(client, settings, again, collector.CollectStats(), max_searches=2)
    assert again.calls and again.calls[0][0] not in [c[0] for c in search.calls]

    # The daily search limit applies.
    limited = settings.model_copy(update={"discovery_daily_search_limit": 0})
    none = BoardSearch()
    s3 = collector.CollectStats()
    collector.search_for_boards(client, limited, none, s3, max_searches=5)
    assert none.calls == [] and "daily_search_limit_reached" in s3.errors


# --------------------------------------------------------------------- API
@pytest.fixture
def api():
    app.dependency_overrides.clear()
    security._jwks_client = None
    with TestClient(app) as client:
        yield client


@pytest.fixture
def users():
    made = [create_user(), create_user()]
    yield [(uid, {"Authorization": f"Bearer {token}"}, token) for uid, token in made]
    for uid, _ in made:
        delete_user(uid)


def test_jobs_api_search_filters_and_saved_jobs(db, settings, api, users):
    client, _ = db
    company = _company(client)
    board = _board(client, "greenhouse", "brightloopsample", company["id"])
    collector.refresh_board(client, settings, make_web().fetcher(settings), board)
    lever = _board(client, "lever", "quietgearssample")
    collector.refresh_board(client, settings, make_web().fetcher(settings), lever)
    (a_id, a, _), _ = users

    # Scope every call to this test's two fictional companies by name, so the
    # assertions hold whatever else the local database already contains.
    def titles(**params):
        found: set[str] = set()
        for name in ("brightloop", "quietgearssample"):
            search = f"{name} {params['q']}" if params.get("q") else name
            res = api.get("/jobs", headers=a, params={"limit": 100, **params, "q": search})
            assert res.status_code == 200, res.text
            found |= {j["title"] for j in res.json()
                      if j["company_name"] in ("Brightloop Software", "Quietgearssample")}
        return found

    assert titles(city="pune") == {"Software Engineer Intern", "Graduate Engineer Trainee", "Embedded Firmware Intern"}
    assert titles(city="bengaluru") == {"Senior Backend Engineer", "QA Engineer"}
    assert titles(city="remote_india") == {"Data Analyst", "Support Engineer"}
    assert titles(experience="internship") == {"Software Engineer Intern", "Embedded Firmware Intern"}
    assert titles(experience="fresher") == {"Graduate Engineer Trainee", "Data Analyst", "Support Engineer"}
    assert titles(source="lever") == {"Embedded Firmware Intern", "QA Engineer", "Support Engineer"}
    assert titles(company_id=company["id"]) == {"Software Engineer Intern", "Graduate Engineer Trainee",
                                                "Senior Backend Engineer", "Data Analyst"}
    assert titles(q="intern firmware") == {"Embedded Firmware Intern"}
    assert titles(q="brightloop analyst") == {"Data Analyst"}

    job = next(j for j in api.get("/jobs", headers=a, params={"q": "brightloop trainee"}).json()
               if j["company_name"] == "Brightloop Software")
    detail = api.get(f"/jobs/{job['id']}", headers=a).json()
    assert detail["apply_url"].startswith("https://job-boards.greenhouse.io/") and detail["last_checked_at"]
    assert detail["experience_evidence"] and not detail["is_saved"]

    assert api.post(f"/jobs/{job['id']}/save", headers=a).status_code == 204
    assert api.post(f"/jobs/{job['id']}/save", headers=a).status_code == 204  # twice is fine
    assert titles(saved="true") == {"Graduate Engineer Trainee"}
    assert api.get(f"/jobs/{job['id']}", headers=a).json()["is_saved"]
    assert api.delete(f"/jobs/{job['id']}/save", headers=a).status_code == 204
    assert titles(saved="true") == set()

    # Closed jobs are hidden by default but can be listed.
    client.table("jobs").update({"status": "closed", "closed_at": datetime.now(timezone.utc).isoformat()}) \
        .eq("id", job["id"]).execute()
    assert "Graduate Engineer Trainee" not in titles()
    assert "Graduate Engineer Trainee" in titles(status="closed")
    # Companies page counts only open jobs.
    card = api.get(f"/companies/{company['id']}", headers=a).json()
    assert card["open_jobs"] == 3


def test_pasted_jobs_are_private_and_their_links_are_never_fetched(db, settings, api, users, monkeypatch):
    (a_id, a, a_token), (b_id, b, b_token) = users
    fetched: list[str] = []
    monkeypatch.setattr(Fetcher, "get", lambda self, url, **kw: fetched.append(url))
    real_send = httpx.Client.send

    def guard_send(self, request, **kwargs):
        if "linkedin" in str(request.url) or "example-jobs" in str(request.url):
            fetched.append(str(request.url))
        return real_send(self, request, **kwargs)
    monkeypatch.setattr(httpx.Client, "send", guard_send)

    res = api.post("/jobs", headers=a, json={
        "title": "Backend Intern at Sample Co", "company_name": "Sample Co", "location": "Pune",
        "job_url": "https://www.linkedin.com/jobs/view/1234567890",
        "description": "Pasted text. Internship for students in Pune. Freshers welcome."})
    assert res.status_code == 201, res.text
    pasted = res.json()
    assert pasted["source"] == "user_pasted" and pasted["is_mine"] and pasted["owner_user_id"] == a_id
    assert pasted["cities"] == ["pune"] and pasted["experience_level"] == "internship"
    assert pasted["job_url"] == "https://www.linkedin.com/jobs/view/1234567890"
    assert fetched == []  # the link was stored, never opened

    # Only its owner can see, save or delete it - also through search.
    assert any(j["id"] == pasted["id"] for j in api.get("/jobs", headers=a, params={"q": "Sample"}).json())
    assert not any(j["id"] == pasted["id"] for j in api.get("/jobs", headers=b, params={"q": "Sample"}).json())
    assert not any(j["id"] == pasted["id"] for j in api.get("/jobs", headers=b, params={"source": "user_pasted"}).json())
    assert api.get(f"/jobs/{pasted['id']}", headers=b).status_code == 404
    assert api.post(f"/jobs/{pasted['id']}/save", headers=b).status_code == 404
    assert api.delete(f"/jobs/{pasted['id']}", headers=b).status_code == 404
    rest = f"{LOCAL_SUPABASE_URL}/rest/v1"
    assert httpx.get(f"{rest}/jobs?id=eq.{pasted['id']}", headers=rest_headers(b_token)).json() == []
    # Even the backend's own role cannot save another user's private job.
    bad = httpx.post(f"{rest}/saved_jobs", headers=service_headers(), json={"user_id": b_id, "job_id": pasted["id"]})
    assert bad.status_code in (400, 401, 403)
    assert httpx.post(f"{rest}/saved_jobs", headers=rest_headers(b_token),
                      json={"user_id": b_id, "job_id": pasted["id"]}).status_code in (400, 401, 403)
    # Users cannot create shared jobs or touch boards.
    assert httpx.post(f"{rest}/jobs", headers=rest_headers(b_token), json={
        "source": "greenhouse", "external_id": "x:1", "title": "Forged", "owner_user_id": None}).status_code in (400, 401, 403)
    assert httpx.get(f"{rest}/job_boards", headers=rest_headers(b_token)).json() == []
    assert httpx.post(f"{rest}/rpc/claim_due_job_boards", headers=rest_headers(b_token),
                      json={"p_limit": 1, "p_stale_seconds": 1}).status_code in (401, 403, 404)

    # Bad links are refused; the owner can delete the job.
    assert api.post("/jobs", headers=a, json={"title": "x", "description": "A description long enough here.",
                                              "job_url": "javascript:alert(1)"}).status_code == 422
    assert api.delete(f"/jobs/{pasted['id']}", headers=a).status_code == 204
    assert api.get(f"/jobs/{pasted['id']}", headers=a).status_code == 404
    assert fetched == []
