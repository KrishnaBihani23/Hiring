"""Checking a tailored line against the profile item it claims to come from.

The model may select, reorder and reword. It may not add. Every line it
returns names a profile item, and this module checks the line against that
item's own words:

* No skill that is not on the profile.
* No number, percentage, amount or date that is not in the source item.
* No company, organisation or certification name that is not in it.
* No claim about years of experience beyond what the item says.
* No unproved level word ("proficient", "expert", "strong", "experienced",
  "advanced"...) unless the source item itself uses that word. A skill being
  listed does not by itself prove any level of ability at it.

A line that fails is not repaired or softened - it is rejected, and the
original wording is used instead. Rejections are kept and shown.
"""

from __future__ import annotations

import re
import unicodedata

from app.matching import skills as skill_vocab

# Numbers worth checking: counts, percentages, amounts, years, marks.
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|percent|k\b|lakh|crore|cgpa|gpa)?", re.I)
_YEARS_RE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:-|to)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)", re.I)

# Years are often written out: "five years", not "5 years".
_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
}
_WORD_YEARS_RE = re.compile(
    r"\b(" + "|".join(_WORD_NUMBERS) + r")\s+(?:\+\s*)?(?:years?|yrs?)\b", re.I)

# A skill named on the profile is not, by itself, a claim about how well it is
# known. Any of these words may only be used if the source item itself says so.
_LEVEL_WORDS = ("proficient", "proficiency", "expert", "expertise", "strong",
                "experienced", "advanced", "skilled", "seasoned", "extensive",
                "mastery", "in-depth", "in depth", "highly skilled")

# Could describe anyone; says nothing a line tied to a real item could not say
# better. Allowed only if the source item uses the same phrase itself.
_FILLER_PHRASES = ("hardworking", "team player", "passionate", "fast learner",
                   "quick learner", "detail-oriented", "detail oriented",
                   "self-motivated", "self motivated", "go-getter", "go getter",
                   "excellent communication skills", "good communication skills",
                   "strong work ethic", "results-oriented", "results oriented")
# Words that look like a name of something: capitalised, or all caps.
_PROPER_RE = re.compile(r"\b(?:[A-Z][A-Za-z0-9&.\-]{1,}(?:\s+[A-Z][A-Za-z0-9&.\-]+)*)\b")

# Ordinary capitalised words that are not the name of a company or a product.
_COMMON = {
    "i", "a", "an", "the", "and", "or", "for", "with", "in", "on", "at", "to", "of", "by", "as",
    "built", "led", "worked", "developed", "designed", "created", "managed", "improved", "reduced",
    "delivered", "team", "teams", "project", "projects", "experience", "skills", "role", "work",
    "using", "used", "including", "across", "from", "during", "while", "through", "over", "under",
    "my", "our", "their", "this", "that", "these", "those", "it", "its", "they", "we", "he", "she",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "present", "current", "ongoing",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "additionally", "however", "moreover", "furthermore", "also", "currently", "previously",
    "recently", "throughout", "alongside", "besides", "overall", "finally", "together",
    "bachelor", "master", "diploma", "degree", "class", "x", "xii", "intern", "internship",
    "fresher", "trainee", "graduate", "engineer", "developer", "analyst", "manager", "consultant",
    "software", "web", "mobile", "data", "cloud", "frontend", "backend", "full", "stack",
}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def _without_control_characters(text: str) -> str:
    """Tabs and newlines become spaces; other control characters go.

    They are not allowed in a .docx or a .pdf, and a tab silently removed
    would run two words together.
    """
    text = text.replace("\t", " ").replace("\r", " ")
    return "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch)[0] != "C")


def _fold(text: str) -> str:
    return normalise(text).casefold()


def item_text(item: dict) -> str:
    """Everything the profile item itself says, as one piece of text."""
    data = item.get("data") or {}
    pieces: list[str] = []
    for value in data.values():
        if isinstance(value, str):
            pieces.append(value)
        elif isinstance(value, (int, float)):
            pieces.append(str(value))
        elif isinstance(value, list):
            pieces.extend(str(v) for v in value)
    if item.get("source_text"):
        pieces.append(str(item["source_text"]))
    return normalise(" ; ".join(p for p in pieces if p))


def _numbers(text: str) -> set[str]:
    out = set()
    for match in _NUMBER_RE.finditer(text):
        digits = re.sub(r"[^\d.]", "", match.group(0))
        if digits.strip("."):
            out.add(digits.rstrip("."))
    return out


def _years_claims(text: str) -> set[float]:
    out: set[float] = set()
    for match in _YEARS_RE.finditer(text):
        for group in match.groups():
            if group:
                out.add(float(group))
    for match in _WORD_YEARS_RE.finditer(text):
        out.add(float(_WORD_NUMBERS[match.group(1).casefold()]))
    return out


def _level_claims(text: str) -> set[str]:
    folded = _fold(text)
    return {word for word in _LEVEL_WORDS if re.search(rf"\b{re.escape(word)}\b", folded)}


def _strip_common(name: str) -> str:
    """The part of a capitalised run that is not an ordinary English word."""
    parts = [p for p in re.split(r"\s+", name) if p]
    while parts and parts[0].casefold().strip(".") in _COMMON:
        parts.pop(0)
    while parts and parts[-1].casefold().strip(".") in _COMMON:
        parts.pop()
    return " ".join(parts)


def _proper_names(text: str) -> set[str]:
    out = set()
    # A name never runs across the end of a sentence: without this,
    # "...PostgreSQL. Additionally..." reads as one name.
    for piece in re.split(r"(?<=[.!?;])\s+|\n+", text):
        out |= _names_in_one_sentence(piece)
    return out


def _names_in_one_sentence(text: str) -> set[str]:
    out = set()
    start = len(text) - len(text.lstrip())
    for match in _PROPER_RE.finditer(text):
        name = match.group(0).strip(" .")
        # One capitalised word opening a sentence is ordinary capitalisation,
        # not the name of anything - unless it is an acronym or a known skill.
        if match.start() == start and " " not in name and not name.isupper() \
                and skill_vocab.canonical(name) is None:
            continue
        parts = [p for p in re.split(r"\s+", name) if p]
        # A single ordinary word at the start of a sentence is not a name.
        if all(p.casefold().strip(".") in _COMMON for p in parts):
            continue
        if len(name) < 3:
            continue
        out.add(name)
    return out


def check_line(line: str, sources: list[dict], profile_skills: set[str]) -> list[str]:
    """Why this line may not be used, if it may not. Empty means it is fine.

    `sources` are the profile items the line says it came from; `profile_skills`
    is every skill name anywhere on the profile.
    """
    text = normalise(line)
    if not text:
        return ["the line is empty"]
    haystack = _fold(" ; ".join(item_text(item) for item in sources))
    problems: list[str] = []

    # 1. skills. A skill counts if it is on the profile as a skill, or if the
    # source item's own words already name it - a line drawn from
    # "Built REST APIs with Python" is the profile's own claim, whether or not
    # REST APIs is also listed as a separate skill.
    allowed_skills = set(profile_skills) | set(skill_vocab.find_in_text(haystack))
    for name in skill_vocab.find_in_text(_fold(text)):
        if name not in allowed_skills:
            problems.append(f'claims the skill "{name}", which is not on the profile')

    # 2. level words ("proficient", "expert", "strong"...). A skill being
    # listed does not by itself prove any level of ability at it - the source
    # item itself must use the same word.
    for word in _level_claims(text) - _level_claims(haystack):
        problems.append(f'uses the level word "{word}", which the source item does not say')

    # 2b. filler that could describe anyone, unless the item itself says it.
    folded_text = _fold(text)
    for phrase in _FILLER_PHRASES:
        if phrase in folded_text and phrase not in haystack:
            problems.append(f'uses the filler phrase "{phrase}", which says nothing specific to this profile')

    # 3. numbers, percentages, amounts, marks
    allowed_numbers = _numbers(haystack)
    for number in _numbers(_fold(text)):
        if number not in allowed_numbers:
            problems.append(f'uses the number "{number}", which is not in the source item')

    # 4. years of experience
    allowed_years = _years_claims(haystack)
    for years in _years_claims(_fold(text)):
        if years not in allowed_years:
            problems.append(f"claims {years:g} years, which the source item does not say")

    # 5. names of companies, products and certifications
    source_names = {_fold(n) for n in _proper_names(" ; ".join(item_text(i) for i in sources))}
    for name in _proper_names(text):
        folded = _fold(name)
        if folded in source_names or folded in haystack:
            continue
        # A reworded sentence often starts with an ordinary word that happens to
        # be capitalised ("Built APIs..."). Strip those and judge what is left,
        # so only a genuinely new name is reported.
        core = _strip_common(name)
        if not core:
            continue
        if _fold(core) in source_names or _fold(core) in haystack:
            continue
        if skill_vocab.canonical(core) and skill_vocab.canonical(core) in profile_skills:
            continue
        problems.append(f'names "{core}", which is not in the source item')

    # Each reason once, in a steady order.
    return sorted(dict.fromkeys(problems))
