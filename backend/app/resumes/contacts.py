"""Finds contact details with plain code (no AI) and removes email addresses
and phone numbers from resume text before any of it is sent to an LLM."""

import re

EMAIL_PLACEHOLDER = "[EMAIL]"
PHONE_PLACEHOLDER = "[PHONE]"

_EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])")
# Candidate phone numbers: digits with common separators. Filtered by digit
# count and shape below so dates, years and CGPA values are not caught.
_PHONE_CANDIDATE_RE = re.compile(r"(?<![\w/.])(\+?\(?\d[\d\s().-]{7,18}\d)(?![\w/])")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>()\"'|,;]+", re.IGNORECASE)
_PROFILE_DOMAINS = (
    "linkedin.com", "github.com", "gitlab.com", "bitbucket.org", "behance.net", "dribbble.com",
    "kaggle.com", "leetcode.com", "codechef.com", "codeforces.com", "hackerrank.com", "medium.com",
)
_BARE_PROFILE_RE = re.compile(
    r"(?<![\w./@])(?:" + "|".join(re.escape(d) for d in _PROFILE_DOMAINS) + r")/[^\s<>()\"'|,;]+",
    re.IGNORECASE,
)
_TRAILING_PUNCTUATION = ".,;:!?)]}'\""

MAX_PER_KIND = 10


def _is_phone(candidate: str) -> bool:
    digits = re.sub(r"\D", "", candidate)
    # A year range like "2019 - 2023" or "2019-2023" is not a phone number.
    if re.fullmatch(r"\(?(19|20)\d{2}\)?\s*[-.]?\s*\(?(19|20)\d{2}\)?", candidate.strip()):
        return False
    if candidate.strip().startswith("+"):
        return 10 <= len(digits) <= 15
    if len(digits) == 10 and digits[0] in "6789":  # Indian mobile
        return True
    if len(digits) == 11 and digits[0] == "0" and digits[1] in "6789":
        return True
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return True
    # Indian landline with STD code, e.g. 080-2345 6789 / 011 2345 6789.
    if len(digits) in (10, 11) and digits[0] == "0" and re.search(r"[\s-]", candidate):
        return True
    return False


def _phone_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for match in _PHONE_CANDIDATE_RE.finditer(text):
        candidate = match.group(1).rstrip(".-) ").lstrip("(")
        if _is_phone(candidate):
            start = match.start(1) + match.group(1).find(candidate)
            spans.append((start, start + len(candidate)))
    return spans


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for value in values:
        key = value.lower()
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out[:MAX_PER_KIND]


def find_contacts(text: str) -> dict[str, list[str]]:
    emails = _dedupe([m.group(0) for m in _EMAIL_RE.finditer(text)])
    without_emails = _EMAIL_RE.sub(" ", text)
    phones = _dedupe([without_emails[a:b].strip() for a, b in _phone_spans(without_emails)])
    links: list[str] = []
    for regex in (_URL_RE, _BARE_PROFILE_RE):
        for match in regex.finditer(without_emails):
            link = match.group(0).rstrip(_TRAILING_PUNCTUATION)
            if len(link) > 8 and "@" not in link:
                links.append(link)
    # Drop bare-domain duplicates of full URLs.
    links = [
        link for link in links
        if not any(other != link and other.lower().endswith(link.lower()) for other in links)
    ]
    return {"emails": emails, "phones": phones, "links": _dedupe(links)}


def redact_contacts(text: str) -> str:
    """Replaces every email address and phone number with a placeholder."""
    text = _EMAIL_RE.sub(EMAIL_PLACEHOLDER, text)
    spans = _phone_spans(text)
    for start, end in reversed(spans):
        text = text[:start] + PHONE_PLACEHOLDER + text[end:]
    return text
