"""Score a job against one user's profile, by code only.

Three rules shape everything here:

* Nothing is invented. Every reason points at a value that is really in the
  user's profile or in the job posting.
* What a posting does not say is "not mentioned", never assumed. A component
  that cannot be judged is left out of the score instead of counted as zero,
  and it lowers the confidence.
* A job whose posting named no location is at most a PARTIAL location match,
  whatever its company's address says.

No model is called: the score must be explainable line by line, and matching
runs over hundreds of jobs per user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

NOT_MENTIONED = "not mentioned"

# City keys used by the collector, and the words a user may have typed.
CITY_WORDS = {
    "pune": ("pune", "pimpri", "chinchwad", "hinjewadi", "baner", "kharadi", "wakad",
             "viman nagar", "magarpatta"),
    "bengaluru": ("bengaluru", "bangalore", "blr"),
    "remote_india": ("remote", "work from home", "wfh", "anywhere", "india"),
}

# Enough of a description to judge skills against. Shorter than this and the
# posting simply does not say what it wants.
MIN_DESCRIPTION_CHARS = 200
# Matching this many of the user's skills counts as a full skills match: a
# fresher's resume lists far more skills than any one job needs.
SKILLS_FOR_FULL_MARK = 5

# Titles that state the level themselves. A posting may give no experience
# field at all and still say plainly in its title that it is not for a fresher.
SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|principal|staff|lead|head|director|vp|manager|architect|"
    r"ii|iii|iv|[3-9]\+\s*years?)\b", re.I)

WEIGHTS = {"skills": 0.40, "role": 0.20, "location": 0.20, "experience": 0.15, "job_type": 0.05}

# A score is an average over the parts that could be judged, so a job is never
# marked down for what its posting left out. The other side of that is this
# guard: when less than half the weight could be judged, one part alone is
# carrying the score, and it is capped rather than reported as a near-perfect
# match. The cap is named in the reasons, so it is never silent.
MIN_JUDGED_WEIGHT = 0.5
CAP_WITHOUT_ENOUGH_EVIDENCE = 70


@dataclass
class Component:
    """One part of the score. `score` is None when it cannot be judged."""

    name: str
    score: float | None
    detail: str
    evidence: list[str] = field(default_factory=list)


@dataclass
class MatchResult:
    score: int                      # 0-100, over the parts that could be judged
    confidence: str                 # high / medium / low
    location_match: str             # confirmed / company_only / none / unknown
    components: list[Component]
    missing: list[str]              # what the posting or profile did not say

    def as_row(self) -> dict:
        return {
            "score": self.score,
            "confidence": self.confidence,
            "location_match": self.location_match,
            "missing_information": self.missing,
            "reasons": [{"part": c.name, "score": c.score, "detail": c.detail,
                         "evidence": c.evidence[:10]} for c in self.components],
        }


# ------------------------------------------------------------------ helpers
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().casefold()


def _mentions(haystack: str, needle: str) -> bool:
    """Whole-word match that survives C++, C#, .NET and Node.js."""
    needle = needle.strip()
    if len(needle) < 2:
        return False
    pattern = re.escape(needle.casefold()).replace(r"\ ", r"\s+")
    left = r"(?<![0-9a-z])" if needle[0].isalnum() else ""
    right = r"(?![0-9a-z])" if needle[-1].isalnum() else ""
    return re.search(left + pattern + right, haystack) is not None


def profile_skills(items: list[dict]) -> list[str]:
    """Skill names the user really has: skill items, plus the technologies
    they listed on their own projects."""
    names: list[str] = []
    seen: set[str] = set()
    for item in items:
        data = item.get("data") or {}
        values: list[str] = []
        if item.get("category") == "skill":
            values = [str(data.get("name") or "")]
        elif item.get("category") == "project":
            values = [str(v) for v in (data.get("technologies") or [])]
        for value in values:
            key = _norm(value)
            if key and key not in seen and len(key) <= 60:
                seen.add(key)
                names.append(value.strip())
    return names


def profile_roles(items: list[dict]) -> list[str]:
    roles: list[str] = []
    for item in items:
        data = item.get("data") or {}
        if item.get("category") in ("experience", "internship"):
            role = str(data.get("role") or "").strip()
            if role:
                roles.append(role)
    return roles


# --------------------------------------------------------------- components
def _skills_component(job: dict, skills: list[str]) -> Component:
    text = _norm(f"{job.get('title') or ''} {job.get('description') or ''} "
                 f"{job.get('department') or ''}")
    if not skills:
        return Component("skills", None, "No skills on your profile yet.")
    if len(_norm(job.get("description") or "")) < MIN_DESCRIPTION_CHARS:
        return Component("skills", None, f"The posting's requirements are {NOT_MENTIONED}.")
    hit = [s for s in skills if _mentions(text, s)]
    score = min(1.0, len(hit) / SKILLS_FOR_FULL_MARK)
    if not hit:
        return Component("skills", 0.0, "None of your skills appear in this posting.")
    return Component("skills", score,
                     f"{len(hit)} of your skills appear in this posting.", hit)


def _role_component(job: dict, wanted: list[str], past: list[str]) -> Component:
    title = _norm(job.get("title") or "")
    if not title:
        return Component("role", None, f"The job title is {NOT_MENTIONED}.")
    hit = [r for r in wanted if _mentions(title, r)]
    if hit:
        return Component("role", 1.0, "The title matches a role you asked for.", hit)
    near = [r for r in past if _mentions(title, r)]
    if near:
        return Component("role", 0.6, "The title matches a role on your resume.", near)
    if not wanted and not past:
        return Component("role", None, "You have not said which roles you want.")
    return Component("role", 0.0, "The title does not match the roles you asked for.")


def _location_component(job: dict, wanted_cities: set[str]) -> tuple[Component, str]:
    """Returns the component and the location_match kind.

    A posting that named no location can never be a full match: the city came
    from the company record, so it scores half at most and is reported as
    `company_only`.
    """
    cities = [c for c in (job.get("cities") or [])]
    confirmed = bool(job.get("location_confirmed", True))
    if not cities:
        return Component("location", None, f"The job location is {NOT_MENTIONED}."), "unknown"
    pretty = ", ".join(c.replace("_", " ") for c in cities)
    if not wanted_cities:
        return Component("location", None, "You have not said where you want to work."), "unknown"
    overlap = [c for c in cities if c in wanted_cities]
    if not overlap:
        return Component("location", 0.0, f"This job is in {pretty}, not where you asked."), "none"
    if confirmed:
        return Component("location", 1.0, f"This job is in {pretty}.", overlap), "confirmed"
    where = overlap[0].replace("_", " ").title()
    return (Component("location", 0.5,
                      f"{where} company, job location {NOT_MENTIONED}.", overlap),
            "company_only")


def _experience_component(job: dict, level: str | None, items: list[dict]) -> Component:
    job_level = job.get("experience_level")
    fresher = level in ("fresher", "0-1") or (
        level is None and not any(i.get("category") == "experience" for i in items))
    title = job.get("title") or ""
    if not job_level and fresher and SENIOR_TITLE_RE.search(title):
        # The posting named no experience field, but its own title says this is
        # a senior role, so this is known - not missing.
        word = SENIOR_TITLE_RE.search(title).group(0)
        return Component("experience", 0.1,
                         "The title says this is a senior role, and you asked for fresher work.",
                         [word])
    if not job_level:
        return Component("experience", None, f"The experience needed is {NOT_MENTIONED}.")
    if not fresher:
        return Component("experience", 0.3,
                         f"This is a {job_level} role; you asked for {level}.")
    return Component("experience", 1.0, f"This is a {job_level} role, which fits you.",
                     [job.get("experience_evidence") or job_level])


def _job_type_component(job: dict, job_types: list[str]) -> Component:
    if not job_types:
        return Component("job_type", None, "You have not said which job types you want.")
    job_level = job.get("experience_level")
    employment = _norm(job.get("employment_type") or "")
    if job_level == "internship" or "intern" in employment:
        kind = "internship"
    elif employment:
        kind = employment.replace(" ", "_")
    else:
        return Component("job_type", None, f"The job type is {NOT_MENTIONED}.")
    if kind in job_types:
        return Component("job_type", 1.0, f"This is {kind.replace('_', ' ')} work, as you asked.")
    return Component("job_type", 0.0, f"This is {kind.replace('_', ' ')} work.")


# -------------------------------------------------------------------- score
def wanted_cities(preferences: dict) -> set[str]:
    """City keys from what the user typed, plus remote-India when they said
    they are happy to work remotely."""
    out: set[str] = set()
    typed = [_norm(v) for v in (preferences.get("locations") or [])]
    for key, words in CITY_WORDS.items():
        if any(any(_mentions(value, word) for word in words) for value in typed):
            out.add(key)
    if "remote" in (preferences.get("work_modes") or []):
        out.add("remote_india")
    return out


def match_job(job: dict, items: list[dict], preferences: dict) -> MatchResult:
    skills = profile_skills(items)
    location, location_match = _location_component(job, wanted_cities(preferences))
    components = [
        _skills_component(job, skills),
        _role_component(job, [r for r in (preferences.get("roles") or []) if r], profile_roles(items)),
        location,
        _experience_component(job, preferences.get("experience_level"), items),
        _job_type_component(job, list(preferences.get("job_types") or [])),
    ]

    judged = [c for c in components if c.score is not None]
    weight = sum(WEIGHTS[c.name] for c in judged)
    score = round(100 * sum(WEIGHTS[c.name] * (c.score or 0) for c in judged) / weight) if weight else 0

    missing = [c.detail for c in components if c.score is None]
    if weight < MIN_JUDGED_WEIGHT and score > CAP_WITHOUT_ENOUGH_EVIDENCE:
        score = CAP_WITHOUT_ENOUGH_EVIDENCE
        missing.append("Too little is stated to score this job any higher.")
    if location_match == "company_only":
        # Known, but only at the company level: say so in the missing list too,
        # so the number is never read as a confirmed Pune match.
        missing.append(f"The job location is {NOT_MENTIONED} on the posting.")

    # Confidence follows how much of the score could actually be judged, and a
    # location that is only known from the company keeps it below high.
    if weight >= 0.85:
        confidence = "high"
    elif weight >= 0.55:
        confidence = "medium"
    else:
        confidence = "low"
    if location_match == "company_only" and confidence == "high":
        confidence = "medium"
    elif location_match == "company_only" and confidence == "medium":
        confidence = "low"

    return MatchResult(score=score, confidence=confidence, location_match=location_match,
                       components=components, missing=missing)
