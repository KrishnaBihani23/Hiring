"""Matching rules without a database: what the score is built from, what
happens when the posting or the profile does not say something, and the rule
that a job with no stated location is never a full location match."""

import pytest

from app.matching.engine import NOT_MENTIONED, WEIGHTS, match_job, profile_skills, wanted_cities

DESCRIPTION = (
    "We are hiring a backend developer for our Pune office. You will build REST APIs "
    "with Python and FastAPI, work with PostgreSQL, and write tests. Freshers welcome; "
    "we will train you on Docker. Knowledge of React is a plus but not required. "
    "Please send your resume through the form on this page to apply for this role."
)


def items(*skills, category="skill"):
    return [{"id": f"i{n}", "category": category, "data": {"name": s}} for n, s in enumerate(skills)]


PREFERENCES = {"roles": ["Backend Developer"], "locations": ["Pune"], "work_modes": ["onsite"],
               "job_types": ["full_time"], "experience_level": "fresher"}


def job(**over):
    base = {"id": "j1", "title": "Backend Developer", "description": DESCRIPTION,
            "cities": ["pune"], "location": "Pune, India", "location_confirmed": True,
            "experience_level": "fresher", "experience_evidence": "Freshers welcome",
            "employment_type": "Full time", "department": None, "company_name": "Acme"}
    base.update(over)
    return base


def part(result, name):
    return next(c for c in result.components if c.name == name)


# ------------------------------------------------------------------ the score
def test_a_job_that_fits_scores_high_with_its_reasons_shown():
    result = match_job(job(), items("Python", "FastAPI", "PostgreSQL", "Docker", "Git"), PREFERENCES)
    assert result.score >= 90 and result.confidence == "high"
    assert result.location_match == "confirmed"
    assert result.missing == []
    skills = part(result, "skills")
    # Only skills really written on the page are given as evidence.
    assert set(skills.evidence) == {"Python", "FastAPI", "PostgreSQL", "Docker"}
    assert "Git" not in skills.evidence


def test_every_reason_names_something_real():
    result = match_job(job(), items("Python"), PREFERENCES)
    for component in result.components:
        assert component.detail.strip()
        for evidence in component.evidence:
            assert evidence and isinstance(evidence, str)


def test_a_job_elsewhere_loses_the_location_part():
    result = match_job(job(cities=["bengaluru"], location="Bengaluru"), items("Python"), PREFERENCES)
    assert result.location_match == "none"
    assert part(result, "location").score == 0.0


# ------------------------------------------- the missing information rule
def test_a_part_that_cannot_be_judged_is_left_out_rather_than_scored_zero():
    """An empty posting says nothing about skills: that part is dropped from
    the score and listed as missing, instead of counting against the job."""
    bare = match_job(job(description=""), items("Python"), PREFERENCES)
    assert part(bare, "skills").score is None
    assert any(NOT_MENTIONED in m for m in bare.missing)
    # Dropping it must not drag the score down to a skills-zero score.
    scored_zero = match_job(job(description="x" * 400), items("Python"), PREFERENCES)
    assert part(scored_zero, "skills").score == 0.0
    assert bare.score > scored_zero.score


def test_an_unknown_experience_level_is_missing_not_a_mismatch():
    result = match_job(job(experience_level=None, experience_evidence=None),
                       items("Python"), PREFERENCES)
    assert part(result, "experience").score is None
    assert any("experience" in m.lower() for m in result.missing)


def test_confidence_falls_as_more_is_missing():
    """Confidence follows how much of the score could be judged, so it never
    rises as more of the posting goes unsaid."""
    rank = {"high": 2, "medium": 1, "low": 0}
    full = match_job(job(), items("Python"), PREFERENCES)
    some = match_job(job(experience_level=None, employment_type=None), items("Python"), PREFERENCES)
    little = match_job(job(description="", experience_level=None, employment_type=None, title=""),
                       items("Python"), {"roles": [], "locations": [], "work_modes": [],
                                         "job_types": [], "experience_level": None})
    assert full.confidence == "high"
    assert little.confidence == "low"
    assert rank[full.confidence] >= rank[some.confidence] > rank[little.confidence]
    assert len(full.missing) < len(some.missing) < len(little.missing)


# ------------------------------------- jobs with no confirmed location
def test_a_job_with_no_confirmed_location_is_never_a_full_location_match():
    """The company's Pune office is confirmed, the job's location is not: a
    partial location match, lower confidence, and said plainly."""
    unconfirmed = job(location=None, location_confirmed=False)
    result = match_job(unconfirmed, items("Python", "FastAPI", "PostgreSQL", "Docker"), PREFERENCES)
    location = part(result, "location")

    assert result.location_match == "company_only"
    assert location.score == 0.5
    assert NOT_MENTIONED in location.detail and "Pune" in location.detail
    assert any(NOT_MENTIONED in m for m in result.missing)

    confirmed = match_job(job(), items("Python", "FastAPI", "PostgreSQL", "Docker"), PREFERENCES)
    assert result.score < confirmed.score
    assert result.confidence != confirmed.confidence
    assert confirmed.confidence == "high" and result.confidence == "medium"


def test_an_unconfirmed_location_keeps_confidence_below_high_even_when_all_else_is_known():
    result = match_job(job(location=None, location_confirmed=False),
                       items("Python", "FastAPI"), PREFERENCES)
    assert result.confidence != "high"


# ----------------------------------------------------------------- details
@pytest.mark.parametrize("skill, text, found", [
    ("C++", "we use C++ daily", True),
    ("C#", "the stack is C# and .NET", True),
    ("Node.js", "node.js on the server", True),
    ("R", "we use R for analysis", False),      # too short to match safely
    ("Java", "JavaScript everywhere", False),   # never a part of another word
    ("Machine Learning", "machine   learning team", True),
])
def test_a_skill_counts_only_on_a_real_word_match(skill, text, found):
    description = text + " " * 0 + " padding." * 40
    result = match_job(job(description=description, title=""), items(skill), PREFERENCES)
    assert (part(result, "skills").evidence == [skill]) is found


def test_project_technologies_count_as_skills_but_nothing_else_does():
    rows = [{"id": "p1", "category": "project", "data": {"name": "Shop", "technologies": ["FastAPI", "Redis"]}},
            {"id": "e1", "category": "experience", "data": {"role": "Intern", "organization": "Acme"}}]
    assert profile_skills(rows) == ["FastAPI", "Redis"]


def test_the_cities_a_user_wants_come_from_what_they_typed():
    assert wanted_cities({"locations": ["Pune"], "work_modes": []}) == {"pune"}
    assert wanted_cities({"locations": ["Bangalore"], "work_modes": ["remote"]}) == {"bengaluru", "remote_india"}
    assert wanted_cities({"locations": [], "work_modes": []}) == set()


def test_the_weights_cover_every_part_and_add_up_to_one():
    result = match_job(job(), items("Python"), PREFERENCES)
    assert {c.name for c in result.components} == set(WEIGHTS)
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_one_part_alone_cannot_carry_a_near_perfect_score():
    """A job that only matches skills, with everything else unstated, is
    capped instead of reported as a near-perfect match - and the cap is said
    out loud rather than applied quietly."""
    nothing_known = {"roles": [], "locations": [], "work_modes": [], "job_types": [],
                     "experience_level": None}
    result = match_job(job(experience_level=None, employment_type=None, title=""),
                       items("Python", "FastAPI", "PostgreSQL", "Docker", "React"), nothing_known)

    judged = [c for c in result.components if c.score is not None]
    assert [c.name for c in judged] == ["skills"] and judged[0].score == 1.0
    assert result.score == 70 and result.confidence == "low"
    assert any("Too little is stated" in line for line in result.missing)

    # With the rest of it stated, the same skills reach a full score.
    full = match_job(job(), items("Python", "FastAPI", "PostgreSQL", "Docker", "React"), PREFERENCES)
    assert full.score == 100


@pytest.mark.parametrize("title, fits", [
    ("Software Engineer", True),
    ("Developer Intern (Full Stack)", True),
    ("Senior Software Engineer", False),
    ("Sr. Backend Developer", False),
    ("Principal Software Engineer", False),
    ("Staff Software Engineer", False),
    ("Lead Software Engineer", False),
    ("Software Engineer III", False),
    ("Engineering Manager", False),
])
def test_a_title_that_names_a_senior_level_is_read_as_such_for_a_fresher(title, fits):
    """A posting with no experience field can still say in its own title that
    it is not for a fresher: that is known, not missing."""
    result = match_job(job(title=title, experience_level=None, experience_evidence=None),
                       items("Python"), PREFERENCES)
    experience = part(result, "experience")
    if fits:
        assert experience.score is None, "nothing stated: left out of the score"
    else:
        assert experience.score == 0.1 and "senior role" in experience.detail
        assert experience.evidence  # the word from the title that said so
