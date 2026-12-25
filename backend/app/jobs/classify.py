"""Where a job is and who it is for, decided by code from the job's own data.

- cities: 'pune', 'bengaluru', and 'remote_india' (remote work that is open
  to people in India). Jobs with none of these are not kept.
- experience_level: 'internship' or 'fresher', only when the job's title or
  text says so (the matching text is saved as evidence). A job that asks
  for 2+ years is never marked fresher.
"""

import re
from dataclasses import dataclass

_PUNE_RE = re.compile(
    r"\bpune\b|\bpoona\b|\bpimpri\b|\bchinchwad\b|\bhinj[ae]wadi\b|\bkharadi\b|\bmagarpatta\b|\bbaner\b|"
    r"\bwakad\b|\bviman\s?nagar\b|\bhadapsar\b|\bkalyani\s?nagar\b|\btalawade\b", re.I)
_BENGALURU_RE = re.compile(r"\bbangalore\b|\bbengaluru\b|\bbanglore\b|\bblr\b|\bwhitefield\b|\belectronic\s+city\b", re.I)
_REMOTE_RE = re.compile(r"\bremote\b|\bwork\s+from\s+home\b|\bwfh\b|\bfully\s+distributed\b|\banywhere\b|\btelecommute\b", re.I)
_INDIA_RE = re.compile(
    r"\bindia\b|\bindian\b|\bapac\b|\basia\b|\basia[- ]pacific\b|"
    r"\b(?:mumbai|delhi|noida|gurgaon|gurugram|hyderabad|chennai|kolkata|ahmedabad|jaipur|kochi|indore|"
    r"chandigarh|coimbatore|nagpur|pune|bengaluru|bangalore)\b", re.I)
# Open to everyone: "Worldwide", "Global", "Anywhere" - but not "Anywhere in Ireland".
_WORLDWIDE_RE = re.compile(r"\bworldwide\b|\bglobal(?:ly)?\b|\banywhere\b(?!\s+in\b)|\banywhere\s+in\s+the\s+world\b", re.I)
_ANYWHERE_IN_REGION_RE = re.compile(r"\banywhere\s+in\s+(?!the\s+world\b|india\b)", re.I)
_OTHER_REGION_RE = re.compile(
    r"\b(?:us|usa|u\.s\.|united\s+states|canada|mexico|latam|latin\s+america|europe|eu|emea|uk|united\s+kingdom|"
    r"germany|france|spain|portugal|netherlands|poland|ireland|australia|new\s+zealand|brazil|argentina|"
    r"singapore|philippines|japan|israel|south\s+africa|nigeria|kenya|americas?|north\s+america|cet|est|pst)\b", re.I)

_INTERN_TITLE_RE = re.compile(r"\bintern(?:ship)?s?\b", re.I)
_INTERN_TYPE_RE = re.compile(r"\bintern", re.I)
_FRESHER_PATTERNS = [
    re.compile(r"\bfreshers?\b", re.I),
    re.compile(r"\bentry[- ]level\b", re.I),
    re.compile(r"\bnew\s+grad(?:uate)?s?\b", re.I),
    re.compile(r"\b(?:recent|fresh)\s+(?:college\s+)?graduates?\b", re.I),
    re.compile(r"\bgraduate\s+(?:trainee|engineer|program(?:me)?|hire)s?\b", re.I),
    re.compile(r"\bcampus\s+(?:hire|hiring|recruitment|drive)s?\b", re.I),
    re.compile(r"\b0\s*(?:-|to|\u2013)\s*[12]\s*\+?\s*(?:years?|yrs?)\b", re.I),
    re.compile(r"\bno\s+(?:prior\s+|previous\s+|professional\s+)?(?:work\s+)?experience\s+(?:is\s+)?(?:required|needed|necessary)\b", re.I),
    re.compile(r"\b(?:batch|class)\s+of\s+20(?:2[4-9]|3\d)\b", re.I),
    re.compile(r"\btrainee\b", re.I),
]
# "3+ years", "2-4 years of experience", "minimum 5 years": not a fresher job.
_YEARS_REQUIRED_RE = re.compile(
    r"\b(?:(?:minimum|min\.?|at\s+least|over)\s+)?([2-9]|1\d)\s*\+?\s*(?:(?:-|to|\u2013)\s*\d+\s*)?(?:years?|yrs?)"
    r"(?:\s+of)?(?:\s+\w+){0,4}\s+experience\b", re.I)
_FRESHER_RANGE_RE = re.compile(r"\b0\s*(?:-|to|\u2013)\s*[12]\s*\+?\s*(?:years?|yrs?)", re.I)
_SENIOR_TITLE_RE = re.compile(r"\b(?:senior|sr\.?|staff|principal|lead|manager|director|head|architect|vp)\b", re.I)


@dataclass
class Placement:
    cities: list[str]
    is_remote: bool


def _snippet(text: str, start: int, end: int, width: int = 80) -> str:
    a, b = max(0, start - width), min(len(text), end + width)
    return re.sub(r"\s+", " ", text[a:b]).strip()[:240]


def classify_location(locations: list[str], *, remote_flag: bool = False, country: str | None = None,
                      company_in_india: bool = False) -> Placement:
    """locations: the job's location strings. remote_flag / country: what the
    board's API says. company_in_india: the company's own site confirmed an
    office in India (then a bare 'Remote' is taken as open to India)."""
    text = " | ".join(loc for loc in locations if loc)
    cities: list[str] = []
    if _PUNE_RE.search(text):
        cities.append("pune")
    if _BENGALURU_RE.search(text):
        cities.append("bengaluru")
    is_remote = remote_flag or bool(_REMOTE_RE.search(text))
    if is_remote:
        india = bool(_INDIA_RE.search(text)) or (country or "").strip().upper() in ("IN", "IND", "INDIA")
        restricted = bool(_OTHER_REGION_RE.search(text) or _ANYWHERE_IN_REGION_RE.search(text)) or \
            bool(country and country.strip().upper() not in ("IN", "IND", "INDIA"))
        worldwide = bool(_WORLDWIDE_RE.search(text))
        bare = not india and not restricted and not worldwide
        if india or (worldwide and not restricted) or (bare and company_in_india):
            cities.append("remote_india")
    return Placement(cities=cities, is_remote=is_remote)


def classify_experience(title: str, description: str, employment_type: str | None = None) -> tuple[str | None, str | None]:
    """(experience_level, evidence)."""
    title = title or ""
    description = description or ""
    match = _INTERN_TITLE_RE.search(title)
    if match:
        return "internship", title.strip()[:240]
    if employment_type and _INTERN_TYPE_RE.search(employment_type):
        return "internship", f"Employment type: {employment_type.strip()[:100]}"
    if _SENIOR_TITLE_RE.search(title):
        return None, None
    text = f"{title}\n{description}"
    # "0-2 years" is fresher-friendly; do not read its "2 years" as a requirement.
    if _YEARS_REQUIRED_RE.search(_FRESHER_RANGE_RE.sub(" ", text)):
        return None, None
    for pattern in _FRESHER_PATTERNS:
        found = pattern.search(text)
        if found:
            return "fresher", _snippet(text, found.start(), found.end())
    return None, None
