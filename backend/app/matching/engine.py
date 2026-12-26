"""Scoring a job against one profile. Code only: no model decides a score.

The rules this follows, in order of importance:

* Only what the user confirmed or entered counts as their profile, and only
  what a posting itself says counts as its requirements.
* A part that cannot be judged is left out of the score, not counted as a
  match and not counted as a failure. The weight moves to the parts that can
  be judged, and the confidence falls.
* A clear experience gap holds the score down however well the rest fits, so
  a fresher never sees a five-year role as a strong match.
* A related skill is never counted as the skill itself. It is shown apart.
* Nothing about a person's name, gender, age, photo, religion, caste, marital
  status or the standing of their college ever reaches a score. None of it is
  read here at all.
* The score says how well a posting lines up with a profile. It is not a
  chance of being selected, and it is labelled that way wherever it is shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.config import Settings
from app.matching import skills as skill_vocab

NOT_MENTIONED = "not mentioned"
SCORE_MEANING = "This score is how well the posting lines up with your profile. It is not a chance of being selected."

# What the user's stated level means in years, for comparing with a posting.
LEVEL_YEARS = {"fresher": 0.0, "0-1": 0.5, "1-3": 2.0, "3-5": 4.0, "5+": 6.0}

CITY_WORDS = {
    "pune": ("pune", "pimpri", "chinchwad", "hinjewadi", "baner", "kharadi", "wakad",
             "viman nagar", "magarpatta"),
    "bengaluru": ("bengaluru", "bangalore", "blr"),
    "remote_india": ("remote", "work from home", "wfh", "anywhere", "india"),
}

PARTS = ("required_skills", "experience", "semantic", "location", "education")

# Titles that state the level themselves. A posting may give no years at all
# and still say plainly in its title that it is not for a fresher.
SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|principal|staff|lead|head of|director|vp|architect|"
    r"manager|ii|iii|iv)\b", re.I)


@dataclass
class Part:
    """One part of the score. `score` is None when it cannot be judged."""

    name: str
    score: float | None
    detail: str
    evidence: list[dict] = field(default_factory=list)


@dataclass
class MatchResult:
    score: int
    confidence: str
    location_match: str          # confirmed / company_only / none / unknown
    location_fit: str
    experience_fit: str
    matching_skills: list[dict]
    missing_skills: list[dict]
    related_skills: list[dict]
    summary: str
    parts: list[Part]
    missing: list[str]
    semantic_similarity: float | None
    weights: dict[str, int]
    capped_by_experience: bool = False

    def as_row(self) -> dict:
        return {
            "score": self.score,
            "confidence": self.confidence,
            "location_match": self.location_match,
            "location_fit": self.location_fit,
            "experience_fit": self.experience_fit,
            "matching_skills": self.matching_skills,
            "missing_skills": self.missing_skills,
            "related_skills": self.related_skills,
            "summary": self.summary,
            "semantic_similarity": self.semantic_similarity,
            "weights": self.weights,
            "missing_information": self.missing,
            "reasons": [{"part": p.name, "score": p.score, "detail": p.detail,
                         "evidence": p.evidence[:12]} for p in self.parts],
        }


def weights_from(settings: Settings) -> dict[str, int]:
    return {
        "required_skills": settings.matching_weight_required_skills,
        "experience": settings.matching_weight_experience,
        "semantic": settings.matching_weight_semantic,
        "location": settings.matching_weight_location,
        "education": settings.matching_weight_education,
    }


# ------------------------------------------------------------ the profile
@dataclass
class Profile:
    """Only confirmed or user-entered items, plus the user's own preferences."""

    skills: dict[str, dict]            # canonical skill -> the profile item it came from
    raw_skills: list[dict]
    degrees: list[dict]
    years: float | None
    years_source: str | None
    preferences: dict

    @property
    def wanted_cities(self) -> set[str]:
        out: set[str] = set()
        typed = [_norm(v) for v in (self.preferences.get("locations") or [])]
        for key, words in CITY_WORDS.items():
            if any(any(_has_word(value, word) for word in words) for value in typed):
                out.add(key)
        if "remote" in (self.preferences.get("work_modes") or []):
            out.add("remote_india")
        return out


def build_profile(items: list[dict], preferences: dict) -> Profile:
    """Reads a profile from items the user has confirmed or entered.

    Only `data` fields that describe ability are read. The institution a
    person attended is never read: its standing must not affect a score.
    """
    skills: dict[str, dict] = {}
    raw: list[dict] = []
    degrees: list[dict] = []
    for item in items:
        data = item.get("data") or {}
        category = item.get("category")
        if category == "skill":
            name = str(data.get("name") or "").strip()
            if not name:
                continue
            raw.append({"name": name, "profile_item_id": item.get("id")})
            known = skill_vocab.canonical(name)
            if known:
                skills.setdefault(known, {"name": known, "as_written": name,
                                          "profile_item_id": item.get("id")})
        elif category == "project":
            for technology in data.get("technologies") or []:
                name = str(technology).strip()
                known = skill_vocab.canonical(name)
                if known:
                    skills.setdefault(known, {"name": known, "as_written": name,
                                              "profile_item_id": item.get("id")})
        elif category == "education":
            degree = str(data.get("degree") or "").strip()
            field_of_study = str(data.get("field_of_study") or "").strip()
            if degree or field_of_study:
                degrees.append({"degree": degree, "field_of_study": field_of_study,
                                "profile_item_id": item.get("id")})

    years, source = _years_from(items, preferences)
    return Profile(skills=skills, raw_skills=raw, degrees=degrees, years=years,
                   years_source=source, preferences=preferences or {})


def _years_from(items: list[dict], preferences: dict) -> tuple[float | None, str | None]:
    """What the user says about their own experience.

    Their stated level is taken first, because they set it themselves. With no
    level set, a profile holding no paid experience is read as fresher.
    """
    level = (preferences or {}).get("experience_level")
    if level in LEVEL_YEARS:
        return LEVEL_YEARS[level], f"you said your experience is {level}"
    jobs = [i for i in items if i.get("category") == "experience"]
    if not jobs:
        internships = [i for i in items if i.get("category") == "internship"]
        if internships:
            return 0.0, "your profile shows internships but no paid roles"
        return None, None
    return None, None


# --------------------------------------------------------------- the parts
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().casefold()


def _has_word(haystack: str, needle: str) -> bool:
    if len(needle) < 2:
        return False
    pattern = re.escape(needle.casefold()).replace(r"\ ", r"\s+")
    return re.search(rf"(?<![0-9a-z]){pattern}(?![0-9a-z])", haystack) is not None


def _skills_part(requirements: dict, profile: Profile) -> tuple[Part, list[dict], list[dict], list[dict]]:
    """Compares what the posting requires with what the profile really holds.

    A requirement counts as met only by the skill itself. A skill in the same
    family is reported under `related` and earns nothing.
    """
    required = requirements.get("required_skills") or []
    if not required:
        return (Part("required_skills", None, f"The skills needed are {NOT_MENTIONED}."), [], [], [])
    if not profile.skills and not profile.raw_skills:
        return (Part("required_skills", None, "Your profile lists no skills yet."), [], [], [])

    matching: list[dict] = []
    missing: list[dict] = []
    related: list[dict] = []
    for entry in required:
        name = str(entry.get("name") or "").strip()
        quote = entry.get("source_text")
        known = skill_vocab.canonical(name) or name
        have = profile.skills.get(known)
        if have:
            matching.append({"name": known, "as_written": have["as_written"],
                             "profile_item_id": have["profile_item_id"], "source_text": quote})
            continue
        near = sorted(s for s in skill_vocab.related_to(known) if s in profile.skills)
        if near:
            related.append({"name": known, "you_have": near, "source_text": quote,
                            "profile_item_id": profile.skills[near[0]]["profile_item_id"]})
        missing.append({"name": known, "source_text": quote})

    met = len(matching)
    score = met / len(required)
    if met == 0:
        detail = f"None of the {len(required)} skills this posting asks for are on your profile."
    else:
        detail = f"{met} of the {len(required)} skills this posting asks for are on your profile."
    if related:
        detail += f" {len(related)} more are related to skills you have, which is not the same thing."
    return Part("required_skills", score, detail, matching), matching, missing, related


def _experience_part(job: dict, requirements: dict, profile: Profile,
                     settings: Settings) -> tuple[Part, str, bool]:
    """How the years the posting asks for sit against the user's own.

    Returns the part, a short fit label, and whether the gap is clear enough
    to hold the whole score down.
    """
    low = requirements.get("min_years")
    high = requirements.get("max_years")
    quote = requirements.get("experience_source_text")
    level = job.get("experience_level")
    evidence = [{"source_text": quote}] if quote else []

    if profile.years is None:
        return (Part("experience", None, "Your profile does not say how much experience you have."),
                NOT_MENTIONED, False)

    # A posting with no years can still name its level in its own title. For
    # someone asking for fresher work that is known, not missing.
    senior = SENIOR_TITLE_RE.search(job.get("title") or "")
    if low is None and high is None and not level and senior and profile.years <= 1:
        return (Part("experience", 0.0,
                     "The title says this is a senior role, and you asked for fresher work.",
                     [{"source_text": senior.group(0)}]),
                f"the title says {senior.group(0).lower()}; you asked for fresher work", True)

    if low is None and high is None and not level:
        return Part("experience", None, f"The experience needed is {NOT_MENTIONED}."), NOT_MENTIONED, False

    if low is None and level in ("fresher", "internship"):
        low, high = 0.0, 1.0
        evidence = [{"source_text": job.get("experience_evidence") or level}]

    low = 0.0 if low is None else low
    gap = low - profile.years
    if gap >= settings.matching_experience_gap_years:
        wanted = f"{low:g}+ years" if high is None else f"{low:g}-{high:g} years"
        return (Part("experience", 0.0,
                     f"This posting asks for {wanted}, more than your {profile.years:g}.", evidence),
                f"asks for {wanted}; you have about {profile.years:g}", True)
    if gap > 0:
        return (Part("experience", 0.5,
                     f"This posting asks for a little more experience than your {profile.years:g} years.",
                     evidence), "slightly above your experience", False)
    if high is not None and profile.years > high + settings.matching_experience_gap_years:
        return (Part("experience", 0.5,
                     f"This posting is aimed at up to {high:g} years; you have more.", evidence),
                f"aimed at up to {high:g} years", False)
    wanted = "a fresher" if low == 0 else f"{low:g}+ years"
    return Part("experience", 1.0, f"This posting is open to {wanted}, which fits you.", evidence), "fits", False


def _semantic_part(similarity: float | None) -> Part:
    if similarity is None:
        return Part("semantic", None, "There is not enough text to compare the work itself.")
    # Cosine runs about 0.3-0.9 for English text from the same model, so the
    # useful band is stretched over the whole 0-1 range.
    score = max(0.0, min(1.0, (similarity - 0.3) / 0.55))
    if score >= 0.7:
        detail = "The work described is close to what your profile describes."
    elif score >= 0.4:
        detail = "The work described overlaps with your profile in part."
    else:
        detail = "The work described is some way from what your profile describes."
    return Part("semantic", score, detail, [{"similarity": round(similarity, 3)}])


def _location_part(job: dict, profile: Profile) -> tuple[Part, str, str]:
    """Location and work mode together. A posting that named no location is at
    most a partial match, whatever its company's address says."""
    cities = list(job.get("cities") or [])
    confirmed = bool(job.get("location_confirmed", True))
    wanted = profile.wanted_cities
    modes = list(profile.preferences.get("work_modes") or [])

    if not cities:
        return Part("location", None, f"The job location is {NOT_MENTIONED}."), "unknown", NOT_MENTIONED
    if not wanted:
        return (Part("location", None, "You have not said where you want to work."),
                "unknown", NOT_MENTIONED)

    overlap = [c for c in cities if c in wanted]
    pretty = ", ".join(c.replace("_", " ") for c in cities)
    if not overlap:
        return (Part("location", 0.0, f"This job is in {pretty}, not where you asked."),
                "none", f"in {pretty}, not where you asked")

    mode_ok = True
    if job.get("is_remote") and modes and "remote" not in modes:
        mode_ok = False
    if not job.get("is_remote") and modes and modes == ["remote"]:
        mode_ok = False

    if not confirmed:
        where = overlap[0].replace("_", " ").title()
        label = f"{where} company, job location {NOT_MENTIONED}"
        return (Part("location", 0.5, f"{label}.", [{"cities": overlap}]), "company_only", label)
    if not mode_ok:
        return (Part("location", 0.5, f"This job is in {pretty}, but not the work mode you asked for.",
                     [{"cities": overlap}]), "confirmed", f"in {pretty}, different work mode")
    return (Part("location", 1.0, f"This job is in {pretty}, where you asked.", [{"cities": overlap}]),
            "confirmed", f"in {pretty}")


def _education_part(job: dict, requirements: dict, profile: Profile) -> Part:
    """Education and job type together: both are pass-or-not details rather
    than a scale."""
    wanted_degrees = requirements.get("education") or []
    job_types = list(profile.preferences.get("job_types") or [])
    level = job.get("experience_level")
    employment = _norm(job.get("employment_type") or "")

    scores: list[float] = []
    evidence: list[dict] = []
    details: list[str] = []

    if wanted_degrees and profile.degrees:
        mine = " ".join(f"{d['degree']} {d['field_of_study']}" for d in profile.degrees).casefold()
        hit = [d for d in wanted_degrees
               if _has_word(mine, _norm(d["name"])) or "graduate" in _norm(d["name"])]
        scores.append(1.0 if hit else 0.0)
        if hit:
            details.append(f"Your {profile.degrees[0]['degree'] or 'degree'} meets what it asks for.")
            evidence.append({"name": hit[0]["name"], "source_text": hit[0].get("source_text"),
                             "profile_item_id": profile.degrees[0]["profile_item_id"]})
        else:
            details.append(f"It asks for {wanted_degrees[0]['name']}, which your profile does not show.")
            evidence.append({"name": wanted_degrees[0]["name"],
                             "source_text": wanted_degrees[0].get("source_text")})

    if job_types:
        kind = "internship" if (level == "internship" or "intern" in employment) else (
            employment.replace(" ", "_") or None)
        if kind:
            scores.append(1.0 if kind in job_types else 0.0)
            details.append(f"This is {kind.replace('_', ' ')} work"
                           + (", as you asked." if kind in job_types else ", which you did not ask for."))

    if not scores:
        return Part("education", None, f"Education and job type are {NOT_MENTIONED}.")
    return Part("education", sum(scores) / len(scores), " ".join(details), evidence)


# -------------------------------------------------------------------- score
def _summary(result_parts: list[Part], matching: list[dict], missing: list[dict],
             location_fit: str, experience_fit: str) -> str:
    bits: list[str] = []
    if matching:
        bits.append("you have " + ", ".join(s["name"] for s in matching[:3])
                    + (f" and {len(matching) - 3} more of its skills" if len(matching) > 3 else ""))
    if missing:
        bits.append("it also asks for " + ", ".join(s["name"] for s in missing[:3]))
    if experience_fit not in (NOT_MENTIONED, "fits"):
        bits.append(f"experience {experience_fit}")
    if location_fit not in (NOT_MENTIONED,):
        bits.append(location_fit)
    if not bits:
        return "Too little is stated in this posting to say much about the fit."
    return (bits[0][0].upper() + bits[0][1:] + ("; " + "; ".join(bits[1:]) if len(bits) > 1 else "")) + "."


def score_job(job: dict, requirements: dict, profile: Profile, similarity: float | None,
              settings: Settings) -> MatchResult:
    weights = weights_from(settings)
    skills_part, matching, missing, related = _skills_part(requirements, profile)
    experience_part, experience_fit, clear_gap = _experience_part(job, requirements, profile, settings)
    location_part, location_match, location_fit = _location_part(job, profile)
    parts = [skills_part, experience_part, _semantic_part(similarity), location_part,
             _education_part(job, requirements, profile)]

    judged = [p for p in parts if p.score is not None]
    total = sum(weights[p.name] for p in judged)
    # The weights add up to 100, so dividing by the weight actually judged
    # gives a 0-1 average: the parts left out move their weight to the rest.
    score = round(100 * sum(weights[p.name] * (p.score or 0) for p in judged) / total) if total else 0

    missing_info = [p.detail for p in parts if p.score is None]
    if location_match == "company_only":
        missing_info.append(f"The job location is {NOT_MENTIONED} on the posting.")

    capped = False
    if clear_gap and score > settings.matching_experience_mismatch_cap:
        score = settings.matching_experience_mismatch_cap
        missing_info.append("The experience gap holds this score down, however well the rest fits.")
        capped = True

    # The skills a posting asks for are the largest part of the score. When the
    # posting never says, the rest of it is carrying everything, so the score
    # is held back rather than presented as a strong match. The cap is named
    # here instead of being applied quietly.
    if skills_part.score is None and score > settings.matching_unknown_requirements_cap:
        score = settings.matching_unknown_requirements_cap
        missing_info.append(
            "This posting does not say what skills it wants, so the score cannot go higher.")
    else:
        # It named only one or two skills: matching them is real, but it is
        # thin evidence of a strong fit, so the score is held back and says so.
        named = len(requirements.get("required_skills") or [])
        if 0 < named < settings.matching_min_requirements_for_full \
                and score > settings.matching_thin_requirements_cap:
            score = settings.matching_thin_requirements_cap
            missing_info.append(
                f"This posting names only {named} skill{'s' if named > 1 else ''}, "
                "which is too little to score it any higher.")

    share = total / sum(weights.values()) if sum(weights.values()) else 0
    if share >= 0.85:
        confidence = "high"
    elif share >= 0.55:
        confidence = "medium"
    else:
        confidence = "low"
    if location_match == "company_only":
        confidence = {"high": "medium", "medium": "low", "low": "low"}[confidence]

    return MatchResult(
        score=score, confidence=confidence, location_match=location_match, location_fit=location_fit,
        experience_fit=experience_fit, matching_skills=matching, missing_skills=missing,
        related_skills=related,
        summary=_summary(parts, matching, missing, location_fit, experience_fit),
        parts=parts, missing=missing_info, semantic_similarity=similarity,
        weights=weights, capped_by_experience=capped)
