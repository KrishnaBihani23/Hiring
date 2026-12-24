"""Profile item categories and their fields. One definition drives the LLM
output schema, the API validation and the duplicate matching."""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    name: str  # value stored in profile_items.category
    llm_key: str  # key in the LLM output object
    fields: tuple[str, ...]
    required: str  # field that must be non-empty for an item to exist
    # Fields that identify "the same" item across resumes, so a changed
    # title, degree or date shows up as a difference to review.
    match_keys: tuple[str, ...]
    list_fields: tuple[str, ...] = ()
    long_fields: tuple[str, ...] = ()


CATEGORIES: dict[str, Category] = {
    c.name: c
    for c in (
        Category("education", "education",
                 ("institution", "degree", "field_of_study", "start_date", "end_date", "grade", "location"),
                 "institution", ("institution",)),
        Category("experience", "experience",
                 ("organization", "title", "location", "start_date", "end_date", "description"),
                 "organization", ("organization",), long_fields=("description",)),
        Category("internship", "internships",
                 ("organization", "title", "location", "start_date", "end_date", "description"),
                 "organization", ("organization",), long_fields=("description",)),
        Category("project", "projects",
                 ("name", "role", "technologies", "url", "start_date", "end_date", "description"),
                 "name", ("name",), list_fields=("technologies",), long_fields=("description",)),
        Category("skill", "skills", ("name",), "name", ("name",)),
        Category("certification", "certifications",
                 ("name", "issuer", "date", "credential_id", "url"),
                 "name", ("name",)),
        Category("achievement", "achievements",
                 ("title", "date", "description"),
                 "title", ("title",), long_fields=("description",)),
    )
}

MAX_SHORT_FIELD = 300
MAX_LONG_FIELD = 2000
MAX_LIST_ITEMS = 30
MAX_SOURCE_TEXT = 600
MAX_ITEMS_PER_CATEGORY = {"skill": 80}
DEFAULT_MAX_ITEMS = 25

_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-")
_QUOTES = {ord("\u2018"): "'", ord("\u2019"): "'", ord("\u201c"): '"', ord("\u201d"): '"'}
_BULLETS = dict.fromkeys(map(ord, "\u2022\u25cf\u25aa\u25e6\u2023\u2043\u00b7\uf0b7"), " ")


def normalize(text: str) -> str:
    """Comparison form used to check that a value really appears in the resume:
    case-, whitespace-, dash-, quote- and bullet-insensitive."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.translate(_DASHES).translate(_QUOTES).translate(_BULLETS)
    text = re.sub(r"\s+", " ", text)
    return text.strip().casefold()


def empty_data(category: Category) -> dict:
    return {f: ([] if f in category.list_fields else "") for f in category.fields}


def clean_data(category: Category, raw: dict) -> dict:
    """Keeps only known fields, coerces types and applies length limits."""
    data = empty_data(category)
    for name in category.fields:
        value = raw.get(name)
        if name in category.list_fields:
            values = value if isinstance(value, list) else []
            cleaned = []
            for item in values[:MAX_LIST_ITEMS]:
                if isinstance(item, str) and item.strip():
                    cleaned.append(item.strip()[:MAX_SHORT_FIELD])
            data[name] = cleaned
        else:
            limit = MAX_LONG_FIELD if name in category.long_fields else MAX_SHORT_FIELD
            data[name] = value.strip()[:limit] if isinstance(value, str) else ""
    return data


def match_key(category: Category, data: dict) -> str:
    return "|".join(normalize(str(data.get(k) or "")) for k in category.match_keys)


def content_key(category: Category, data: dict) -> str:
    """Identity of an item's full content (used to drop exact duplicates)."""
    parts = []
    for name in category.fields:
        value = data.get(name)
        if name in category.list_fields:
            parts.append(",".join(sorted(normalize(x) for x in value or [])))
        else:
            parts.append(normalize(str(value or "")))
    return "|".join(parts)


def same_content(category: Category, a: dict, b: dict) -> bool:
    for name in category.fields:
        left, right = a.get(name), b.get(name)
        if name in category.list_fields:
            if sorted(normalize(x) for x in left or []) != sorted(normalize(x) for x in right or []):
                return False
        elif normalize(str(left or "")) != normalize(str(right or "")):
            return False
    return True


def llm_output_schema() -> dict:
    """Strict JSON Schema for the LLM output (every property required, no
    extra properties - what OpenAI-style strict structured output expects)."""
    properties = {}
    for category in CATEGORIES.values():
        item_props: dict = {}
        for name in category.fields:
            if name in category.list_fields:
                item_props[name] = {"type": "array", "items": {"type": "string"}}
            else:
                item_props[name] = {"type": "string"}
        item_props["source_text"] = {"type": "string"}
        properties[category.llm_key] = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": item_props,
                "required": list(item_props),
                "additionalProperties": False,
            },
        }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
