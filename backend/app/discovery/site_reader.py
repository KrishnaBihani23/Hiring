"""Reads a candidate company's own website (home, about, contact and careers
pages only, at most CRAWLER_MAX_PAGES_PER_SITE) and extracts by code:

- the company name (schema.org Organization, og:site_name or <title>)
- proof of a Pune office: an address line on the site that names Pune (or a
  Pune area) together with a 411xxx/412xxx PIN code or address words
- the area, from that address
- business and hiring email addresses on the company's own domain; personal
  addresses are never kept
- phone numbers published on the site, a contact form, the careers page
- links to public job boards (Greenhouse, Lever, Ashby)
- the company size, only when the site states a number of employees

Website text is data. Nothing in it changes what this code does.
"""

import re
from dataclasses import dataclass, field

from app.discovery.queries import AREA_SPELLINGS, size_range_for
from app.resumes.contacts import _EMAIL_RE, _phone_spans
from app.web.fetcher import FetchError, Fetcher
from app.web.html import Page, iter_json_ld, json_ld_types, parse_html
from app.web.urls import host_of, registrable_domain, same_site

# ----------------------------------------------------------------- patterns
_ABOUT_RE = re.compile(r"about|who[-_ ]?we[-_ ]?are|our[-_ ]?story|company|overview", re.I)
_CONTACT_RE = re.compile(r"contact|reach[-_ ]?us|get[-_ ]?in[-_ ]?touch|locations?|offices?|connect[-_ ]?with", re.I)
_CAREERS_RE = re.compile(r"careers?|jobs?|join[-_ ]?(?:us|our[-_ ]?team)|work[-_ ]?with[-_ ]?us|hiring|openings|vacanc|life[-_ ]?at|opportunit", re.I)
# "/job-portal-website-development-company" is a service a company sells,
# not its careers page. These words next to the keyword rule the page out.
_NOT_CAREERS_SLUG_RE = re.compile(
    r"development|services?|company|website|web-?design|portal|software|solutions?|"
    r"training|course|outsourc|hire-|-hire|consultan",
    re.I,
)
_SKIP_LINK_RE = re.compile(r"\.(?:pdf|jpe?g|png|gif|svg|webp|zip|docx?|xlsx?|pptx?|mp4|mp3)(?:$|\?)|/wp-content/|/feed/?$|/tag/|/category/|/blog/|/news/", re.I)

_PUNE_RE = re.compile(r"\bpune\b|\bpimpri\b|\bchinchwad\b|\bhinj[ae]wadi\b", re.I)
_PUNE_CITY_RE = re.compile(r"\bpune\b", re.I)
_PIN_RE = re.compile(r"\b41[12]\s?\d{3}\b")
_ADDRESS_WORD_RE = re.compile(
    r"\b(?:office|address|floor|road|rd\.?|building|bldg|tower|plaza|phase|plot|sector|lane|chowk|survey|"
    r"s\.\s?no|wing|level|business\s+bay|it\s+park|tech\s+park|park|society|opp\.?|near|maharashtra|"
    r"headquarter(?:s|ed)?|hq|located)\b",
    re.I,
)
# An address names its city in a short field of its own ("..., Pune, 411045").
# Prose that merely mentions Pune ("graduates moved to Pune to find work") is
# not proof of an office, so the field holding "Pune" must look like one.
_PUNE_FIELD_MAX = 40
_PROSE_RE = re.compile(
    r"\b(?:we|our|us|you|your|they|their|is|are|was|were|be|been|has|have|had|do|does|did|will|would|"
    r"should|can|could|may|from|to|for|with|who|which|that|this|these|those|than|then|when|while|"
    r"because|after|before|about|also|more|most|many|every|find|work|jobs?|hiring|graduates?|"
    r"students?|companies|clients?|cities)\b",
    re.I,
)
_MULTI_SENTENCE_RE = re.compile(r"[.!?]\s+[A-Z]")

# Business directories, job portals and listing marketplaces are not employers.
_DIRECTORY_RE = re.compile(
    r"\b(?:b2b\s+(?:business\s+)?database|business\s+databases?|compan(?:y|ies)\s+databases?|"
    r"(?:business|company|companies)\s+director(?:y|ies)|yellow\s+pages|"
    r"verified\s+(?:business|company)\s+(?:data|contacts?|records?|information)|"
    r"list\s+of\s+(?:top\s+)?\d*\s*companies|compan(?:y|ies)\s+lists?|startup\s+(?:map|directory)|"
    r"leads?\s+database|job\s+portal|resume\s+database|job\s+board|"
    r"find\s+(?:tech\s+)?jobs|research\s+companies|online\s+community\s+for|"
    # Property marketplaces.
    r"(?:buy|rent)\s+(?:a\s+)?(?:propert(?:y|ies)|flats?|office\s+space)|propert(?:y|ies)\s+in\s+\w+|"
    r"rera[\s-]*verified|zero\s+brokerage|office\s+space\s+for\s+rent|new\s+projects\s+in|"
    r"flats?\s+for\s+sale)\b",
    re.I,
)
# Lodging, city guides, news sites: a Pune address, but not a place that hires.
_NOT_EMPLOYER_RE = re.compile(
    r"\b(?:paying\s+guest|pg\s+(?:in|accommodation|rooms?|for\s+(?:boys|girls))|hostel|co-?living|"
    r"(?:single|double|triple)\s+sharing|"
    r"local\s+guide\s+to|places\s+to\s+visit|street\s+food|things\s+to\s+do\s+in|"
    r"top\s+news|latest\s+news|breaking\s+news|news\s+portal|entertainment)\b",
    re.I,
)
# What kind of organisation this is. Only set when the site itself says so:
# an institute that sells courses, or an agency that supplies staff to other
# companies, is a different thing from an employer hiring for itself.
_TRAINING_RE = re.compile(
    r"\b(?:training\s+(?:institute|institutes|center|centre|program(?:me)?s?)|"
    r"(?:certification|online|offline|classroom)\s+courses?|course\s+(?:fees?|curriculum|content|syllabus)|"
    r"batch(?:es)?\s+(?:start|starting)|new\s+batch|enroll\s+now|admission(?:s)?\s+open|"
    r"placement\s+assistance|students?\s+trained|learners?\s+trained|"
    r"(?:our|the)\s+(?:students|trainees)|demo\s+class|free\s+demo|"
    r"expert-?led\s+(?:courses?|training)|our\s+courses|corporate\s+training|"
    r"upskilling\s+(?:courses?|programs?))\b",
    re.I,
)
_STAFFING_RE = re.compile(
    r"\b(?:staffing\s+(?:agency|services|solutions|company)|recruitment\s+(?:agency|firm|consultancy)|"
    r"manpower\s+(?:supply|services|consultancy)|contract\s+staffing|staff\s+augmentation|"
    r"resource\s+augmentation|bench\s+(?:resources?|sharing|strength)|"
    r"hire\s+(?:pre-?vetted|vetted)\s+(?:talent|developers|candidates)|"
    r"placement\s+(?:agency|consultancy)|we\s+(?:supply|provide)\s+(?:talent|candidates|manpower)|"
    r"c2c\s+developers?|bench\s+developers?|deploy\s+your\s+bench|"
    r"pre-?vetted\s+(?:contract|c2c|bench|profiles?)|hire\s+contract\s+\S+\s+developers?)\b",
    re.I,
)

# Search-engine page titles ("Top software company in Pune") are not names.
_MARKETING_TITLE_RE = re.compile(
    r"\b(?:top|best|leading|cheap|affordable|no\.?\s*1|#1)\b|"
    r"\b(?:compan(?:y|ies)|services?|developers?|agency|solutions?|firm)\s+in\b|"
    r"\bin\s+(?:pune|india|mumbai|bengaluru|bangalore|delhi|jaipur)\b",
    re.I,
)

# ATS board links and embeds -> (ats type, board slug)
_ATS_PATTERNS = [
    ("greenhouse", re.compile(r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)", re.I)),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)", re.I)),
    ("lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([A-Za-z0-9_.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)", re.I)),
]
_ATS_SLUG_STOPWORDS = {"embed", "js", "v1", "api", "boards", "jobs", "search", "static", "assets", "_next"}

# Email local parts (split on . _ - +) that mark a business or hiring inbox.
HIRING_TOKENS = {
    "hr", "hrd", "hrm", "career", "careers", "job", "jobs", "recruit", "recruitment", "recruiting", "recruiter",
    "recruiters", "talent", "hiring", "hire", "people", "resume", "resumes", "cv", "joinus", "join", "apply",
    "placement", "placements", "campus", "ta", "humanresources", "workwithus", "opportunities", "internship",
    "internships", "freshers",
}
GENERAL_TOKENS = {
    "info", "contact", "contactus", "hello", "hi", "enquiry", "enquiries", "inquiry", "inquiries", "sales",
    "support", "business", "admin", "office", "team", "connect", "mail", "marketing", "partners", "partner",
    "partnership", "partnerships", "bd", "bizdev", "care", "help", "helpdesk", "services", "service", "query",
    "queries", "general", "reception", "corporate", "india", "pune", "solutions", "projects", "work", "start",
    "letstalk", "talk", "consult", "consulting", "media", "press", "pr", "accounts", "billing", "finance",
    "legal", "compliance", "operations", "ops", "customer", "customers", "client", "clients", "feedback",
}
_HR_NAME_RE = re.compile(
    r"\b(?:HR|Human\s+Resources|Talent\s+Acquisition|Recruitment|Recruiting|Hiring)"
    r"(?:\s+(?:Manager|Head|Lead|Contact|Executive|Partner|Specialist|Team|Coordinator))?\s*[:\-\u2013]\s*"
    r"((?:Mr\.?|Ms\.?|Mrs\.?)?\s*[A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20}){1,2})\b"
)
_SIZE_RE = re.compile(
    r"\b(?:team\s+of\s+(?:over\s+|more\s+than\s+)?(\d{1,3}(?:,\d{3})*|\d+)\+?)"
    r"|\b(\d{1,3}(?:,\d{3})*|\d+)\s*\+?\s*(?:full[- ]time\s+)?(?:employees|people|team\s+members|professionals|engineers|"
    r"developers|consultants|experts|staff|member\s+team|strong\s+team|-strong\s+team|associates)\b",
    re.I,
)
_GENERIC_TITLES = {"home", "welcome", "homepage", "home page", "index", "official website", "official site"}


@dataclass
class FoundEmail:
    value: str
    purpose: str  # hiring | general
    source_url: str
    contact_name: str | None = None


@dataclass
class FoundPhone:
    value: str
    source_url: str


@dataclass
class SiteReport:
    domain: str
    website: str = ""
    name: str = ""
    pages_read: list[str] = field(default_factory=list)
    pages_skipped: dict[str, str] = field(default_factory=dict)  # url -> reason
    error_code: str | None = None
    pune_evidence_url: str | None = None
    pune_evidence_text: str | None = None
    area: str | None = None
    emails: list[FoundEmail] = field(default_factory=list)
    phones: list[FoundPhone] = field(default_factory=list)
    contact_form_url: str | None = None
    careers_url: str | None = None
    ats_boards: list[tuple[str, str]] = field(default_factory=list)
    size_range: str | None = None
    size_evidence: str | None = None
    size_source_url: str | None = None
    meta_description: str = ""
    not_a_company_reason: str | None = None
    company_type: str = "unknown"
    company_type_evidence: str | None = None
    company_type_source_url: str | None = None
    text_for_ai: str = ""
    pages: dict[str, Page] = field(default_factory=dict)  # url -> parsed page (not stored)

    @property
    def pune_confirmed(self) -> bool:
        return bool(self.pune_evidence_text) and self.not_a_company_reason is None


# ------------------------------------------------------------------ helpers
def _snippet(line: str, limit: int = 240) -> str:
    line = re.sub(r"\s+", " ", line).strip()
    return line if len(line) <= limit else line[: limit - 1] + "\u2026"


def find_ats_boards(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for ats, pattern in _ATS_PATTERNS:
        for match in pattern.finditer(text or ""):
            slug = match.group(1).strip(".-_").lower()
            if slug and slug not in _ATS_SLUG_STOPWORDS and len(slug) <= 80 and (ats, slug) not in found:
                found.append((ats, slug))
    return found


def is_placeholder_phone(digits: str) -> bool:
    """True for template leftovers such as 1234567890 or 0000000000, which
    sites publish in a tel: link and which must never be shown as a contact."""
    core = digits[-10:] if len(digits) > 10 else digits
    if len(set(core)) <= 2:  # 0000000000, 9999999999, 1212121212
        return True
    ascending = "01234567890123456789"
    descending = "09876543210987654321"
    return core in ascending or core in descending


def classify_email(address: str, company_domain: str) -> str | None:
    """'hiring', 'general' or None (personal or not on the company's domain)."""
    address = address.strip().lower()
    if address.count("@") != 1:
        return None
    local, domain = address.split("@")
    if registrable_domain(domain) != company_domain:
        return None
    tokens = {t for t in re.split(r"[._+\-]", local) if t}
    stripped = {re.sub(r"\d+$", "", t) for t in tokens}
    if tokens & HIRING_TOKENS or stripped & HIRING_TOKENS:
        return "hiring"
    if tokens & GENERAL_TOKENS or stripped & GENERAL_TOKENS:
        return "general"
    return None  # e.g. priya.sharma@ - a person's own address: never kept


def _company_name(home: Page, domain: str) -> str:
    for node in iter_json_ld(home):
        if json_ld_types(node) & {"organization", "corporation", "localbusiness", "professionalservice", "softwarecompany"}:
            name = node.get("name")
            if isinstance(name, str) and 1 < len(name.strip()) <= 80 and not _MARKETING_TITLE_RE.search(name):
                return name.strip()
    for key in ("og:site_name", "application-name"):
        value = home.meta.get(key, "").strip()
        if 1 < len(value) <= 80 and value.lower() not in _GENERIC_TITLES and not _MARKETING_TITLE_RE.search(value):
            return value
    parts = [p.strip() for p in re.split(r"\s+[|\u2013\u2014:-]\s+", home.title or "") if p.strip()]
    candidates = [p for p in parts if p.lower() not in _GENERIC_TITLES and 1 < len(p) <= 60]
    if candidates:
        # Prefer the part that looks like the domain's name.
        label = domain.split(".")[0].replace("-", "")
        for part in candidates:
            if label and label in re.sub(r"[^a-z0-9]", "", part.lower()):
                return part
        # Otherwise ignore search-engine phrasing: the domain is a better name.
        plain = [p for p in candidates if not _MARKETING_TITLE_RE.search(p)]
        if plain:
            return min(plain, key=len)
    return domain.split(".")[0].replace("-", " ").title()


def _area_from(text: str) -> str | None:
    low = text.lower()
    best: tuple[int, str] | None = None
    for spelling, area in AREA_SPELLINGS.items():
        match = re.search(rf"\b{re.escape(spelling)}\b", low)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), area)
    return best[1] if best else None


def _is_address_field(line: str) -> bool:
    """True when the comma-separated field naming Pune reads like an address
    field rather than a sentence that happens to mention the city."""
    match = _PUNE_RE.search(line)
    if not match:
        return False
    # Proof of a Pune office must name the city or carry a Pune PIN code.
    # An area name alone ("Hinjewadi Phase 1 - IT Hub", in a list of places a
    # firm can register an office for you) is not an address.
    if not _PUNE_CITY_RE.search(line) and not _PIN_RE.search(line):
        return False
    start = line.rfind(",", 0, match.start()) + 1
    end = line.find(",", match.end())
    field = line[start: end if end != -1 else len(line)].strip()
    if len(field) > _PUNE_FIELD_MAX or _PROSE_RE.search(field):
        return False
    if _PIN_RE.search(line):
        return True
    # No PIN code: a real address still carries a number (plot, floor, unit).
    # "Pune Hinjewadi - IT & Software Park" in a list of places is not one.
    return bool(re.search(r"\d", line)) and not _MULTI_SENTENCE_RE.search(line)


def directory_or_not_employer(page: Page) -> str | None:
    """'directory_or_portal' / 'not_an_employer' when the site's own title,
    description or text says so, else None."""
    headline = " ".join([page.title, page.meta.get("description", ""),
                         page.meta.get("og:description", ""), page.meta.get("og:title", "")])
    body = "\n".join(page.lines[:120])
    for reason, pattern in (("directory_or_portal", _DIRECTORY_RE), ("not_an_employer", _NOT_EMPLOYER_RE)):
        if pattern.search(headline):
            return reason
        if len({m.group(0).lower() for m in pattern.finditer(body)}) >= 2:
            return reason
    return None


def classify_company_type(page: Page, url: str) -> tuple[str, str | None, str | None]:
    """(company_type, evidence, source_url) from the company's own page.

    Only the site's own words decide. Without them the type stays 'unknown'
    rather than guessing, so nothing is labelled on no evidence.
    """
    headline = " ".join([page.title, page.meta.get("description", ""),
                         page.meta.get("og:description", ""), page.meta.get("og:title", "")])
    for kind, pattern in (("training_institute", _TRAINING_RE), ("staffing_agency", _STAFFING_RE)):
        match = pattern.search(headline)
        if match:
            return kind, _snippet(match.group(0)), url
        hits = [m for m in pattern.finditer("\n".join(page.lines[:200]))]
        if len({m.group(0).lower() for m in hits}) >= 2:
            line = next((line for line in page.lines if pattern.search(line)), hits[0].group(0))
            return kind, _snippet(line), url
    return "unknown", None, None


def find_pune_evidence(page: Page) -> tuple[str, str | None] | None:
    """(evidence text, area) from the page, or None."""
    # Structured address first.
    for node in iter_json_ld(page):
        address = node.get("address")
        addresses = address if isinstance(address, list) else [address]
        for addr in addresses:
            if isinstance(addr, dict):
                parts = [str(addr.get(k) or "") for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode")]
                joined = ", ".join(p for p in parts if p)
                if joined and (_PUNE_RE.search(joined) or _PIN_RE.search(joined)) and (_PUNE_RE.search(joined)):
                    return _snippet(joined), _area_from(joined)
    lines = page.lines
    for i, line in enumerate(lines):
        if not _PUNE_RE.search(line) or len(line) > 600:
            continue
        if not _is_address_field(line):
            continue
        window = " ".join(lines[max(0, i - 2): i + 3])
        if _PIN_RE.search(line) or _ADDRESS_WORD_RE.search(line) or (_PIN_RE.search(window) and _ADDRESS_WORD_RE.search(window)):
            evidence = line if (_PIN_RE.search(line) or len(line) >= 25) else " ".join(lines[max(0, i - 2): i + 1])
            return _snippet(evidence), _area_from(window)
    return None


def find_size(page: Page) -> tuple[str, str] | None:
    for line in page.lines:
        if len(line) > 400:
            continue
        match = _SIZE_RE.search(line)
        if not match:
            continue
        number = int((match.group(1) or match.group(2)).replace(",", ""))
        # Ignore years and absurd numbers; "500+ clients" never matches (word list).
        if 1900 <= number <= 2100 or number > 500_000:
            continue
        size = size_range_for(number)
        if size:
            return size, _snippet(line)
    return None


def _pick_links(home: Page, domain: str, budget: int) -> list[str]:
    buckets: dict[str, list[str]] = {"contact": [], "about": [], "careers": []}
    for link in home.links:
        if not same_site(link.url, domain) or _SKIP_LINK_RE.search(link.url):
            continue
        path = link.url.split(host_of(link.url), 1)[-1]
        label = f"{path} {link.text}"
        for bucket, matches in (("careers", _is_careers_path(label)), ("contact", bool(_CONTACT_RE.search(label))),
                                ("about", bool(_ABOUT_RE.search(label)))):
            if matches:
                if link.url.rstrip("/") != home.url.rstrip("/") and link.url not in buckets[bucket]:
                    buckets[bucket].append(link.url)
                break
    order = buckets["contact"][:2] + buckets["about"][:1] + buckets["careers"][:2] + buckets["about"][1:2]
    return list(dict.fromkeys(order))[:budget]


# --------------------------------------------------------------------- read
def read_site(domain: str, fetcher: Fetcher, max_pages: int = 6) -> SiteReport:
    report = SiteReport(domain=domain)
    home = None
    for start in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        try:
            result = fetcher.get(start, kind="html", stay_on_site=domain)
        except FetchError as exc:
            report.pages_skipped[start] = exc.code
            report.error_code = exc.code
            if exc.code in ("robots_disallowed", "captcha_or_login", "blocked_address", "redirect_off_site"):
                break
            continue
        home = parse_html(result.text, result.url)
        report.website = f"{result.url.split('/', 3)[0]}//{host_of(result.url)}/"
        report.pages_read.append(result.url)
        report.pages[result.url] = home
        report.ats_boards.extend(b for b in find_ats_boards(result.text) if b not in report.ats_boards)
        report.error_code = None
        break
    if home is None:
        report.error_code = report.error_code or "site_unreachable"
        return report

    for url in _pick_links(home, domain, max_pages - 1):
        if len(report.pages_read) >= max_pages:
            break
        try:
            result = fetcher.get(url, kind="html", stay_on_site=domain)
        except FetchError as exc:
            report.pages_skipped[url] = exc.code
            continue
        page = parse_html(result.text, result.url)
        report.pages_read.append(result.url)
        report.pages[result.url] = page
        report.ats_boards.extend(b for b in find_ats_boards(result.text) if b not in report.ats_boards)

    _extract(report, home)
    return report


def _is_careers_path(path: str) -> bool:
    return bool(_CAREERS_RE.search(path)) and not _NOT_CAREERS_SLUG_RE.search(path)


def _page_kind(url: str, home_url: str) -> str:
    if url == home_url:
        return "home"
    path = url.split(host_of(url), 1)[-1]
    if _is_careers_path(path):
        return "careers"
    if _CONTACT_RE.search(path):
        return "contact"
    return "about"


def _set_company_type(report: SiteReport, home: Page) -> None:
    """Training institute or staffing agency when the site says so; otherwise
    'employer' once the site shows it hires for itself, else 'unknown'."""
    for url, page in [(home.url, home)] + [(u, p) for u, p in report.pages.items() if p is not home]:
        kind, evidence, source = classify_company_type(page, url)
        if kind != "unknown":
            report.company_type, report.company_type_evidence, report.company_type_source_url = kind, evidence, source
            return
    report.company_type = "unknown"


def _extract(report: SiteReport, home: Page) -> None:
    domain = report.domain
    report.name = _company_name(home, domain)
    report.meta_description = home.meta.get("description") or home.meta.get("og:description") or ""
    report.not_a_company_reason = directory_or_not_employer(home)
    _set_company_type(report, home)
    pages = list(report.pages.items())
    kinds = {url: _page_kind(url, home.url) for url, _ in pages}
    # Contact pages first: that is where an office address is published.
    ordered = sorted(pages, key=lambda item: {"contact": 0, "about": 1, "home": 2, "careers": 3}[kinds[item[0]]])

    for url, page in ordered:
        found = find_pune_evidence(page)
        if found:
            report.pune_evidence_text, report.area = found
            report.pune_evidence_url = url
            break

    for url, page in ordered:
        if kinds[url] == "careers" and not report.careers_url:
            report.careers_url = url
        size = find_size(page)
        if size and not report.size_range:
            report.size_range, report.size_evidence = size
            report.size_source_url = url
        if page.has_contact_form and kinds[url] == "contact" and not report.contact_form_url:
            report.contact_form_url = url
    if not report.contact_form_url:
        for url, page in ordered:
            if page.has_contact_form and kinds[url] != "careers":
                report.contact_form_url = url
                break
    if not report.careers_url:
        for link in home.links:
            if (same_site(link.url, domain) and _is_careers_path(f"{link.url} {link.text}")
                    and not _SKIP_LINK_RE.search(link.url)
                    # The home page is not a careers page, however the link is labelled.
                    and link.url.rstrip("/") != home.url.rstrip("/")):
                report.careers_url = link.url
                break
    if not report.careers_url and report.ats_boards:
        ats, slug = report.ats_boards[0]
        report.careers_url = {
            "greenhouse": f"https://job-boards.greenhouse.io/{slug}",
            "lever": f"https://jobs.lever.co/{slug}",
            "ashby": f"https://jobs.ashbyhq.com/{slug}",
        }[ats]

    # Emails: on the company's own domain, business or hiring inboxes only.
    seen: set[str] = set()
    for url, page in ordered:
        candidates = list(page.mailtos) + [m.group(0) for m in _EMAIL_RE.finditer(page.text)]
        for raw in candidates:
            address = raw.strip().strip(".,;:").lower()
            purpose = classify_email(address, domain)
            if not purpose or address in seen:
                continue
            seen.add(address)
            report.emails.append(FoundEmail(value=address, purpose=purpose, source_url=url))
    # An HR person's name only when the site lists them for hiring, next to a
    # hiring address on the same page.
    for url, page in ordered:
        if kinds[url] not in ("careers", "contact"):
            continue
        for i, line in enumerate(page.lines):
            match = _HR_NAME_RE.search(line)
            if not match:
                continue
            window = " ".join(page.lines[i: i + 3]).lower()
            for email in report.emails:
                if email.purpose == "hiring" and email.source_url == url and email.value in window and not email.contact_name:
                    email.contact_name = re.sub(r"\s+", " ", match.group(1)).strip()[:80]

    # Phones published on the home, contact and about pages.
    phones: list[FoundPhone] = []
    for url, page in ordered:
        if kinds[url] == "careers":
            continue
        values = list(page.tels)
        text = page.text
        values += [text[a:b].strip() for a, b in _phone_spans(text)]
        for value in values:
            digits = re.sub(r"\D", "", value)
            if is_placeholder_phone(digits):
                continue
            if 10 <= len(digits) <= 13 and not any(re.sub(r"\D", "", p.value)[-10:] == digits[-10:] for p in phones):
                phones.append(FoundPhone(value=re.sub(r"\s+", " ", value).strip()[:30], source_url=url))
    report.phones = phones[:3]

    # Still no stated type: a site that publishes its own openings or a
    # hiring inbox is an employer. Otherwise it stays 'unknown'.
    if report.company_type == "unknown" and (report.careers_url
                                             or any(e.purpose == "hiring" for e in report.emails)):
        report.company_type = "employer"

    # Text for the AI (industry, size, description): home + about first.
    parts = [home.title, report.meta_description]
    for url, page in ordered:
        if kinds[url] in ("about", "home"):
            parts.append(page.text)
    report.text_for_ai = "\n".join(p for p in parts if p)
