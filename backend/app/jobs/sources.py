"""Reads jobs from public job boards into one common format.

- Greenhouse: GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
- Lever:      GET https://api.lever.co/v0/postings/{site}?mode=json
- Ashby:      GET https://api.ashbyhq.com/posting-api/job-board/{name}
- Careers pages: only schema.org JobPosting data (JSON-LD) on the page, and
  only when robots.txt allows it.

These are the companies' official public job APIs (no login, no keys). A
fetch that fails, or returns something that is not a job list, raises
BoardError - the caller must then NOT close any jobs.
"""

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.jobs import careers_text
from app.web.fetcher import FetchError, Fetcher
from app.web.html import iter_json_ld, json_ld_types, parse_html
from app.web.urls import normalize_url, registrable_domain

MAX_DESCRIPTION = 20000
MAX_JOBS_PER_BOARD = 2000
# Board APIs return every posting with its full description in one response.
MAX_API_BYTES = 20_000_000


class BoardError(Exception):
    """code: board_not_found, board_unavailable, board_invalid_response,
    robots_disallowed, captcha_or_login, ..."""

    def __init__(self, code: str, permanent: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.permanent = permanent


@dataclass
class RawJob:
    external_id: str
    title: str
    description: str = ""
    locations: list[str] = field(default_factory=list)
    remote_flag: bool = False
    country: str | None = None
    employment_type: str | None = None
    department: str | None = None
    job_url: str | None = None
    apply_url: str | None = None
    posted_at: str | None = None
    source_url: str | None = None  # the page this job was read from


@dataclass
class BoardResult:
    jobs: list[RawJob]
    board_name: str | None = None


def html_to_text(value: str) -> str:
    if not value:
        return ""
    page = parse_html(f"<div>{value}</div>", "https://example.invalid/")
    return "\n".join(page.lines)[:MAX_DESCRIPTION]


def _iso_from_ms(ms) -> str | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _iso(value) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(value.strip()[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _url(value) -> str | None:
    return normalize_url(value) if isinstance(value, str) else None


def _str(value, limit: int = 300) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _get_json(fetcher: Fetcher, url: str):
    try:
        return fetcher.get(url, kind="json", check_robots=False, max_bytes=MAX_API_BYTES).text
    except FetchError as exc:
        if exc.code == "not_found":
            raise BoardError("board_not_found", permanent=True) from exc
        raise BoardError(f"board_{exc.code}") from exc


def _load(text: str):
    import json
    try:
        return json.loads(text)
    except ValueError as exc:
        raise BoardError("board_invalid_response") from exc


# ------------------------------------------------------------- Greenhouse
def fetch_greenhouse(fetcher: Fetcher, token: str) -> BoardResult:
    data = _load(_get_json(fetcher, f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"))
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise BoardError("board_invalid_response")
    jobs = []
    for item in data["jobs"][:MAX_JOBS_PER_BOARD]:
        if not isinstance(item, dict) or item.get("id") is None or not _str(item.get("title")):
            continue
        locations = [_str((item.get("location") or {}).get("name"))]
        for office in item.get("offices") or []:
            if isinstance(office, dict):
                locations += [_str(office.get("name")), _str(office.get("location"))]
        departments = [_str(d.get("name")) for d in item.get("departments") or [] if isinstance(d, dict)]
        url = _url(item.get("absolute_url"))
        jobs.append(RawJob(
            external_id=f"{token}:{item['id']}",
            title=_str(item["title"]),
            # Greenhouse sends the description as escaped HTML.
            description=html_to_text(html_lib.unescape(item.get("content") or "")),
            locations=[loc for loc in dict.fromkeys(locations) if loc],
            department=departments[0] if departments else None,
            job_url=url, apply_url=url,
            posted_at=_iso(item.get("first_published") or item.get("updated_at")),
        ))
    name = None
    try:
        meta = _load(fetcher.get(f"https://boards-api.greenhouse.io/v1/boards/{token}", kind="json",
                                 check_robots=False).text)
        name = _str(meta.get("name"), 200) if isinstance(meta, dict) else None
    except (FetchError, BoardError):
        pass  # the job list is what matters
    return BoardResult(jobs=jobs, board_name=name or None)


# ------------------------------------------------------------------ Lever
def fetch_lever(fetcher: Fetcher, site: str) -> BoardResult:
    data = _load(_get_json(fetcher, f"https://api.lever.co/v0/postings/{site}?mode=json"))
    if not isinstance(data, list):
        raise BoardError("board_invalid_response")
    jobs = []
    for item in data[:MAX_JOBS_PER_BOARD]:
        if not isinstance(item, dict) or not item.get("id") or not _str(item.get("text")):
            continue
        categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        locations = [_str(categories.get("location"))] + [_str(x) for x in categories.get("allLocations") or []]
        parts = [_str(item.get("descriptionPlain"), MAX_DESCRIPTION)]
        for block in item.get("lists") or []:
            if isinstance(block, dict):
                parts.append(_str(block.get("text")))
                parts.append(html_to_text(block.get("content") or ""))
        parts.append(_str(item.get("additionalPlain"), MAX_DESCRIPTION))
        jobs.append(RawJob(
            external_id=f"{site}:{item['id']}",
            title=_str(item["text"]),
            description="\n".join(p for p in parts if p)[:MAX_DESCRIPTION],
            locations=[loc for loc in dict.fromkeys(locations) if loc],
            remote_flag=_str(item.get("workplaceType")).lower() == "remote",
            country=_str(item.get("country"), 10) or None,
            employment_type=_str(categories.get("commitment")) or None,
            department=_str(categories.get("department") or categories.get("team")) or None,
            job_url=_url(item.get("hostedUrl")), apply_url=_url(item.get("applyUrl")) or _url(item.get("hostedUrl")),
            posted_at=_iso_from_ms(item.get("createdAt")),
        ))
    return BoardResult(jobs=jobs)


# ------------------------------------------------------------------ Ashby
def fetch_ashby(fetcher: Fetcher, name: str) -> BoardResult:
    data = _load(_get_json(fetcher, f"https://api.ashbyhq.com/posting-api/job-board/{name}"))
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise BoardError("board_invalid_response")
    jobs = []
    for item in data["jobs"][:MAX_JOBS_PER_BOARD]:
        if not isinstance(item, dict) or not _str(item.get("title")) or item.get("isListed") is False:
            continue
        job_url = _url(item.get("jobUrl"))
        job_id = _str(item.get("id"), 100) or (job_url.rstrip("/").rsplit("/", 1)[-1] if job_url else "")
        if not job_id:
            continue
        locations = [_str(item.get("location"))]
        country = None
        for extra in item.get("secondaryLocations") or []:
            if isinstance(extra, dict):
                locations.append(_str(extra.get("location")))
        address = ((item.get("address") or {}).get("postalAddress") or {}) if isinstance(item.get("address"), dict) else {}
        if isinstance(address, dict):
            locations.append(", ".join(_str(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")
                                       if _str(address.get(k))))
            country = _str(address.get("addressCountry"), 40) or None
        jobs.append(RawJob(
            external_id=f"{name}:{job_id}",
            title=_str(item["title"]),
            description=_str(item.get("descriptionPlain"), MAX_DESCRIPTION) or html_to_text(item.get("descriptionHtml") or ""),
            locations=[loc for loc in dict.fromkeys(locations) if loc],
            remote_flag=bool(item.get("isRemote")) or _str(item.get("workplaceType")).lower() == "remote",
            country=country,
            employment_type=_str(item.get("employmentType")) or None,
            department=_str(item.get("department") or item.get("team")) or None,
            job_url=job_url, apply_url=_url(item.get("applyUrl")) or job_url,
            posted_at=_iso(item.get("publishedAt")),
        ))
    return BoardResult(jobs=jobs)


# ----------------------------------------------------- schema.org careers
def _place_text(place) -> list[str]:
    out = []
    places = place if isinstance(place, list) else [place]
    for p in places:
        if isinstance(p, dict):
            address = p.get("address") if isinstance(p.get("address"), dict) else p
            parts = [_str(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if address.get(k)]
            if isinstance(address.get("addressCountry"), dict):
                parts.append(_str(address["addressCountry"].get("name")))
            if not parts and _str(p.get("name")):
                parts.append(_str(p.get("name")))  # e.g. {"@type": "Country", "name": "India"}
            if parts:
                out.append(", ".join(x for x in parts if x))
        elif isinstance(p, str):
            out.append(_str(p))
    return out


def fetch_schema_org(fetcher: Fetcher, careers_url: str, allow_text: bool = True,
                     llm_fallback=None) -> BoardResult:
    """Open roles on the careers page itself (no other pages).

    JobPosting JSON-LD first. When the page has none, the roles it lists in
    plain text are read by code (app/jobs/careers_text.py) under the same
    robots.txt, rate, size and address limits. ``allow_text`` is False for a
    training institute, whose careers page lists courses, not vacancies.
    """
    domain = registrable_domain(careers_url.split("/")[2]) if "//" in careers_url else None
    try:
        result = fetcher.get(careers_url, kind="html", check_robots=True, stay_on_site=domain)
    except FetchError as exc:
        permanent = exc.code in ("robots_disallowed", "captcha_or_login", "not_found")
        raise BoardError(exc.code if exc.code in ("robots_disallowed", "captcha_or_login") else f"board_{exc.code}",
                         permanent=permanent) from exc
    page = parse_html(result.text, result.url)
    jobs = []
    for node in iter_json_ld(page):
        if "jobposting" not in json_ld_types(node):
            continue
        title = _str(node.get("title"))
        if not title:
            continue
        identifier = node.get("identifier")
        ident = _str(identifier.get("value") if isinstance(identifier, dict) else identifier, 200)
        url = _url(node.get("url")) or result.url
        locations = _place_text(node.get("jobLocation"))
        remote = _str(node.get("jobLocationType")).upper() == "TELECOMMUTE"
        if remote:
            locations += ["Remote"] + _place_text(node.get("applicantLocationRequirements"))
        key = ident or hashlib.sha1(f"{title}|{url}|{'/'.join(locations)}".encode()).hexdigest()[:20]
        employment = node.get("employmentType")
        employment = ", ".join(employment) if isinstance(employment, list) else _str(employment)
        jobs.append(RawJob(
            external_id=f"{result.url}#{key}"[:500],
            title=title,
            description=html_to_text(node.get("description") or ""),
            locations=[loc for loc in dict.fromkeys(locations) if loc],
            remote_flag=remote,
            employment_type=employment or None,
            job_url=url, apply_url=url,
            posted_at=_iso(node.get("datePosted")),
        ))
    if jobs or not allow_text:
        return BoardResult(jobs=jobs[:MAX_JOBS_PER_BOARD])

    # No structured data: read what the page itself lists.
    items = careers_text.extract_jobs(page, result.url)
    if not items and llm_fallback is not None:
        # Only when code found nothing, and only inside the jobs AI budget.
        items = llm_fallback(page, result.url)
    for item in items:
        location = item["location"]
        experience = item["experience"]
        details = [f"Experience: {experience}"] if experience != careers_text.NOT_MENTIONED else []
        jobs.append(RawJob(
            external_id=item["external_id"],
            title=item["title"],
            description=" ".join(details),
            locations=[location] if location != careers_text.NOT_MENTIONED else [],
            job_url=item["job_url"], apply_url=item["job_url"],
            source_url=item["source_url"],
        ))
    return BoardResult(jobs=jobs[:MAX_JOBS_PER_BOARD])


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby, "schema_org": fetch_schema_org}


def fetch_board(fetcher: Fetcher, ats_type: str, slug: str) -> BoardResult:
    return FETCHERS[ats_type](fetcher, slug)


def board_url(ats_type: str, slug: str) -> str:
    return {
        "greenhouse": f"https://job-boards.greenhouse.io/{slug}",
        "lever": f"https://jobs.lever.co/{slug}",
        "ashby": f"https://jobs.ashbyhq.com/{slug}",
    }.get(ats_type, slug)
