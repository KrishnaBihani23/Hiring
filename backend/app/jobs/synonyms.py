"""Common synonyms for job search, shared by the Jobs page and chat's
`search_jobs` tool, so a search for one common spelling or abbreviation also
finds postings using another."""

import re

GROUPS: list[frozenset[str]] = [
    frozenset({"machine learning", "ml", "ai/ml", "ai ml"}),
    frozenset({"artificial intelligence", "ai"}),
    frozenset({"frontend", "front-end", "front end"}),
    frozenset({"backend", "back-end", "back end"}),
    frozenset({"full stack", "full-stack", "fullstack"}),
    frozenset({"javascript", "js"}),
    frozenset({"typescript", "ts"}),
    frozenset({"qa", "quality assurance", "testing", "tester"}),
    frozenset({"devops", "dev ops"}),
    frozenset({"ui/ux", "ui ux", "ui", "ux"}),
    frozenset({"data science", "data scientist"}),
    frozenset({"nlp", "natural language processing"}),
]


def _contains_phrase(low: str, phrase: str) -> bool:
    """Whether `phrase` appears in `low` as whole words, not as a stray
    substring inside another word - "ui" must not match inside
    "quietgearssample"."""
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", low) is not None


def expand(text: str) -> list[str]:
    """Extra phrases worth searching for, given the user's query text.

    Matches whole phrases in `text` (not single tokens), so a multi-word
    synonym like "machine learning" is found even though the search itself
    splits the query into words. Returns only the ADDED phrases, sorted.
    """
    low = text.casefold()
    found: set[str] = set()
    for group in GROUPS:
        if any(_contains_phrase(low, phrase) for phrase in group):
            found |= group
    return sorted(p for p in found if not _contains_phrase(low, p))
