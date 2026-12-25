"""Job sources and classification without a database, using saved fixtures
(tests/fixtures/ats, tests/fixtures/web): Greenhouse, Lever, Ashby and
schema.org parsing, API failures, robots.txt, city / remote-India rules,
fresher / internship evidence, HTML in descriptions, pasted-job validation."""

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.jobs.classify import classify_experience, classify_location
from app.jobs.schemas import JobCreate
from app.jobs.sources import BoardError, fetch_board
from tests.fake_web import FakeWeb, fixture_json

GH = "https://boards-api.greenhouse.io/v1/boards/brightloopsample"
LEVER = "https://api.lever.co/v0/postings/quietgearssample?mode=json"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/injectcosample"


@pytest.fixture
def settings():
    return Settings(_env_file=None, crawler_min_delay_seconds=0.0)


@pytest.fixture
def web():
    w = FakeWeb()
    w.json(f"{GH}/jobs?content=true", fixture_json("greenhouse_brightloopsample.json"))
    w.json(GH, fixture_json("greenhouse_brightloopsample_board.json"))
    w.json(LEVER, fixture_json("lever_quietgearssample.json"))
    w.json(ASHBY, fixture_json("ashby_injectcosample.json"))
    return w


def _by_title(result):
    return {job.title: job for job in result.jobs}


def test_greenhouse_jobs_are_read_into_the_common_format(settings, web):
    result = fetch_board(web.fetcher(settings), "greenhouse", "brightloopsample")
    assert result.board_name == "Brightloop Software"
    jobs = _by_title(result)
    intern = jobs["Software Engineer Intern"]
    assert intern.external_id == "brightloopsample:1001"
    assert intern.job_url == "https://job-boards.greenhouse.io/brightloopsample/jobs/1001" == intern.apply_url
    assert "Pune, Maharashtra, India" in intern.locations and intern.department == "Engineering"
    assert intern.description.startswith("Six-month internship") and "<p>" not in intern.description
    assert intern.posted_at.startswith("2026-12-01")
    # Scripts and markup in descriptions never become text.
    trainee = jobs["Graduate Engineer Trainee"]
    assert "alert" not in trainee.description and "<script" not in trainee.description
    assert "onerror" not in jobs["Data Analyst"].description


def test_lever_and_ashby_jobs_are_read(settings, web):
    lever = _by_title(fetch_board(web.fetcher(settings), "lever", "quietgearssample"))
    intern = lever["Embedded Firmware Intern"]
    assert intern.external_id == "quietgearssample:a1b2c3d4-0001" and intern.employment_type == "Internship"
    assert intern.apply_url.endswith("/apply") and intern.country == "IN" and "Write firmware" in intern.description
    assert lever["Support Engineer"].remote_flag
    ashby = _by_title(fetch_board(web.fetcher(settings), "ashby", "injectcosample"))
    assert set(ashby) == {"Firmware Engineer", "Graduate Software Engineer"}  # unlisted job skipped
    grad = ashby["Graduate Software Engineer"]
    assert grad.remote_flag and "Bengaluru" in grad.locations and grad.country == "India"
    assert grad.external_id == "injectcosample:f0e1d2c3-0002"


def test_schema_org_jobposting_on_a_careers_page(settings, web):
    result = fetch_board(web.fetcher(settings), "schema_org", "https://jsonldjobs.test/careers")
    jobs = _by_title(result)
    assert set(jobs) == {"Junior Web Developer", "Data Analyst"}
    dev = jobs["Junior Web Developer"]
    assert dev.external_id.endswith("#WD-101") and dev.locations == ["Baner, Pune, MH, IN"]
    assert dev.description == "Freshers welcome. Build websites for our clients."
    analyst = jobs["Data Analyst"]
    assert analyst.remote_flag and "India" in analyst.locations and analyst.job_url == "https://jsonldjobs.test/careers"


def test_schema_org_careers_page_respects_robots_txt(settings, web):
    with pytest.raises(BoardError) as err:
        fetch_board(web.fetcher(settings), "schema_org", "https://quietgears.test/careers")
    assert err.value.code == "robots_disallowed" and err.value.permanent
    assert "https://quietgears.test/careers" not in web.urls()


@pytest.mark.parametrize("response, code, permanent", [
    (httpx.Response(500, text="oops"), "board_server_error", False),
    (httpx.Response(503, text="down"), "board_server_error", False),
    (httpx.Response(429, text="slow down"), "board_rate_limited", False),
    (httpx.Response(404, json={"ok": False}), "board_not_found", True),
    (httpx.Response(200, text="<html>maintenance</html>", headers={"content-type": "text/html"}), "board_not_json", False),
    (httpx.Response(200, json={"unexpected": True}), "board_invalid_response", False),
    (httpx.Response(200, text="{broken", headers={"content-type": "application/json"}), "board_invalid_response", False),
])
def test_api_failures_raise_and_never_look_like_an_empty_board(settings, response, code, permanent):
    web = FakeWeb()
    web.route(f"{GH}/jobs?content=true", response)
    with pytest.raises(BoardError) as err:
        fetch_board(web.fetcher(settings), "greenhouse", "brightloopsample")
    assert (err.value.code, err.value.permanent) == (code, permanent)


def test_api_timeouts_raise(settings):
    web = FakeWeb()

    def slow(request):
        raise httpx.ConnectTimeout("timeout", request=request)
    web.route(LEVER, slow)
    with pytest.raises(BoardError) as err:
        fetch_board(web.fetcher(settings), "lever", "quietgearssample")
    assert err.value.code == "board_timeout"


# ------------------------------------------------------------ classification
@pytest.mark.parametrize("locations, remote, country, india_company, expected", [
    (["Pune, Maharashtra, India"], False, None, False, ["pune"]),
    (["Hinjewadi Phase 1"], False, None, False, ["pune"]),
    (["Bengaluru, Karnataka"], False, None, False, ["bengaluru"]),
    (["Pune", "Bangalore"], False, None, False, ["pune", "bengaluru"]),
    (["Remote - India"], False, None, False, ["remote_india"]),
    (["Remote"], True, "IN", False, ["remote_india"]),
    (["Remote", "Worldwide"], False, None, False, ["remote_india"]),
    (["Remote - APAC"], False, None, False, ["remote_india"]),
    (["Remote - US"], False, None, False, []),
    (["Anywhere in the United States"], False, None, False, []),
    (["Anywhere in Ireland"], False, None, True, []),
    (["Remote - European Union"], True, "European Union", True, []),
    (["Remote"], True, None, False, []),        # unknown region, unknown company: not kept
    (["Remote"], True, None, True, ["remote_india"]),  # company with a confirmed office in India
    (["London"], False, "GB", True, []),
    (["Mumbai"], False, None, False, []),
])
def test_city_and_remote_india_rules(locations, remote, country, india_company, expected):
    placement = classify_location(locations, remote_flag=remote, country=country, company_in_india=india_company)
    assert placement.cities == expected


@pytest.mark.parametrize("title, text, employment, expected", [
    ("Software Engineer Intern", "", None, "internship"),
    ("Embedded Firmware Engineer", "", "Internship", "internship"),
    ("Graduate Engineer Trainee", "", None, "fresher"),
    ("Backend Developer", "Freshers from the 2025 batch can apply.", None, "fresher"),
    ("Data Analyst", "0-2 years experience.", None, "fresher"),
    ("Support Engineer", "Entry-level role.", None, "fresher"),
    ("Engineer", "No prior experience required.", None, "fresher"),
    ("Backend Developer", "Build APIs in Python.", None, None),        # nothing says fresher
    ("Senior Backend Engineer", "Freshers will not be considered.", None, None),
    ("QA Engineer", "2-4 years of experience in test automation.", None, None),
    ("Engineer", "Freshers welcome but 3+ years of relevant experience required.", None, None),
    ("Engineering Manager", "entry-level team", None, None),
])
def test_fresher_and_internship_only_when_the_text_says_so(title, text, employment, expected):
    level, evidence = classify_experience(title, text, employment)
    assert level == expected
    assert (evidence is not None) == (expected is not None)
    if level == "fresher":
        assert evidence.lower() in f"{title} {text}".lower() or any(w in evidence.lower() for w in ("fresher", "0-2", "entry", "experience", "trainee"))


# ------------------------------------------------------------- pasted jobs
def test_pasted_job_validation():
    job = JobCreate(title="  Backend Intern  ", description="Pasted description of at least twenty chars.",
                    job_url="https://www.linkedin.com/jobs/view/123")
    assert job.title == "Backend Intern" and job.job_url.startswith("https://www.linkedin.com")
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "ftp://x.test/job"):
        with pytest.raises(ValidationError):
            JobCreate(title="x", description="A description that is long enough.", job_url=bad)
    with pytest.raises(ValidationError):
        JobCreate(title="x", description="short")
    assert JobCreate(title="x", description="A description that is long enough.", job_url="  ").job_url is None
