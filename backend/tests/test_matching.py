"""Matching rules without a database or a model.

Five made-up profiles and a set of postings live in tests/matching_fixtures.py,
together with the good and bad matches expected of each profile - written
before the scoring was ever run against them. These tests hold the scoring to
that list, and cover the rules around it: missing information, a clear
experience gap, related skills, prompt injection in job text, and the fact
that nothing personal reaches a score.

Semantic similarity is passed in rather than computed, so these tests need no
model and no network. The real embeddings are exercised in
test_matching_local.py.
"""

import pytest

from app.core.config import Settings
from app.matching import requirements as reqs
from app.matching import skills as skill_vocab
from app.matching.embeddings import profile_text
from app.matching.engine import NOT_MENTIONED, SCORE_MEANING, build_profile, score_job, weights_from
from tests.matching_fixtures import EXPECTED, JOBS, PROFILES, job

# A neutral similarity, so these tests measure the rules and not the model.
NEUTRAL = 0.6


@pytest.fixture
def settings():
    return Settings(_env_file=None)


def profile_of(key: str):
    spec = PROFILES[key]
    return build_profile(spec["items"], spec["preferences"])


def score(profile_key: str, job_key: str, settings, *, similarity=NEUTRAL, **over):
    posting = job(job_key, **over)
    requirements = reqs.extract_by_code(posting["title"], posting["description"])
    return score_job(posting, requirements, profile_of(profile_key), similarity, settings)


def part(result, name):
    return next(p for p in result.parts if p.name == name)


# ------------------------------------------------- the written expectations
@pytest.mark.parametrize("profile_key", list(PROFILES))
def test_each_profile_matches_what_was_expected_of_it(profile_key, settings):
    """Every posting written down as a good match for this profile must score
    above every posting written down as a bad one."""
    expected = EXPECTED[profile_key]
    good = {key: score(profile_key, key, settings).score for key in expected["good"]}
    bad = {key: score(profile_key, key, settings).score for key in expected["bad"]}

    assert min(good.values()) > max(bad.values()), (
        f"{PROFILES[profile_key]['label']}: good={good} bad={bad}")
    assert min(good.values()) >= 60, f"a good match should be clearly good: {good}"


@pytest.mark.parametrize("profile_key", list(PROFILES))
def test_a_good_match_explains_itself_with_real_evidence(profile_key, settings):
    """Every skill claimed as matching must name a profile item and the job
    text it was asked for in."""
    key = EXPECTED[profile_key]["good"][0]
    posting = job(key)
    result = score(profile_key, key, settings)
    item_ids = {item["id"] for item in PROFILES[profile_key]["items"]}

    assert result.matching_skills, "a good match should name the skills it matched"
    for skill in result.matching_skills:
        assert skill["profile_item_id"] in item_ids
        assert reqs.appears_in(skill["source_text"], f"{posting['title']}\n{posting['description']}")
    for skill in result.missing_skills:
        assert reqs.appears_in(skill["source_text"], f"{posting['title']}\n{posting['description']}")
    assert result.summary and result.summary.endswith(".")
    assert SCORE_MEANING.startswith("This score is how well")


# -------------------------------------------------------- missing information
def test_a_part_that_cannot_be_judged_is_neither_a_match_nor_a_failure(settings):
    """An empty posting says nothing about skills: that part is left out of the
    score and reported, instead of counting as zero."""
    empty = score("python_ai_fresher", "no_description", settings)
    assert part(empty, "required_skills").score is None
    assert any(NOT_MENTIONED in line for line in empty.missing)

    # Zero matched skills is a real failure and must score below "unknown".
    none_matched = score("commerce_fresher", "backend_mid", settings)
    assert part(none_matched, "required_skills").score == 0.0
    assert none_matched.score < empty.score


def test_a_posting_that_never_says_what_it_wants_is_not_a_strong_match(settings):
    result = score("backend_3y", "no_description", settings)
    assert result.score == settings.matching_unknown_requirements_cap
    assert result.confidence == "low"
    assert any("does not say what skills it wants" in line for line in result.missing)


def test_confidence_follows_how_much_could_be_judged(settings):
    rank = {"high": 2, "medium": 1, "low": 0}
    full = score("backend_3y", "backend_mid", settings)
    bare = score("backend_3y", "no_description", settings)
    assert full.confidence == "high" and bare.confidence == "low"
    assert rank[full.confidence] > rank[bare.confidence]
    assert len(full.missing) < len(bare.missing)


def test_a_profile_with_no_skills_is_not_scored_on_skills(settings):
    posting = job("backend_mid")
    bare = build_profile([], {"locations": ["Pune"], "work_modes": ["onsite"],
                              "job_types": ["full_time"], "experience_level": "3-5"})
    result = score_job(posting, reqs.extract_by_code(posting["title"], posting["description"]),
                       bare, NEUTRAL, settings)
    assert part(result, "required_skills").score is None
    assert "no skills" in part(result, "required_skills").detail


# ----------------------------------------------------------- experience gap
def test_a_fresher_never_sees_a_five_year_role_as_a_strong_match(settings):
    result = score("python_ai_fresher", "lead_data_scientist", settings, similarity=0.9)
    assert result.capped_by_experience
    assert result.score <= settings.matching_experience_mismatch_cap
    assert "8+ years" in result.experience_fit
    assert any("experience gap" in line for line in result.missing)
    # Even a perfect skills and location fit cannot lift it.
    assert part(result, "location").score == 1.0


def test_the_gap_is_measured_against_what_the_user_said(settings):
    """The same posting is a gap for a fresher and a fit for a three-year
    developer."""
    fresher = score("python_ai_fresher", "backend_mid", settings)
    experienced = score("backend_3y", "backend_mid", settings)

    # The gap is recognised for the fresher and holds the score at or below
    # the cap; for the three-year developer the same posting simply fits.
    assert part(fresher, "experience").score == 0.0
    assert "3+ years" in fresher.experience_fit
    assert fresher.score <= settings.matching_experience_mismatch_cap
    assert part(experienced, "experience").score == 1.0
    assert experienced.experience_fit == "fits"
    assert not experienced.capped_by_experience
    assert experienced.score > fresher.score


def test_a_posting_that_says_nothing_about_experience_is_not_a_gap(settings):
    result = score("python_ai_fresher", "no_description", settings)
    assert part(result, "experience").score is None
    assert not result.capped_by_experience
    assert result.experience_fit == NOT_MENTIONED


# -------------------------------------------------------------- related skills
def test_a_related_skill_is_never_counted_as_the_skill_itself(settings):
    """The frontend fresher knows React. A posting asking for Vue gets a
    related entry, never a match."""
    result = score("frontend_fresher", "vue_fresher", settings)
    names = {s["name"] for s in result.matching_skills}
    assert "Vue" not in names
    assert "Vue" in {s["name"] for s in result.missing_skills}
    related = {s["name"]: s["you_have"] for s in result.related_skills}
    assert related.get("Vue") == ["React"]
    assert "related" in part(result, "required_skills").detail

    # And it scores below the posting that asks for React itself.
    assert result.score < score("frontend_fresher", "frontend_fresher", settings).score


@pytest.mark.parametrize("a, b, related", [
    ("React", "Vue", True),
    ("PostgreSQL", "MySQL", True),
    ("Python", "Java", False),
    ("Tally", "QuickBooks", True),
    ("GST", "React", False),
])
def test_only_skills_in_the_same_family_count_as_related(a, b, related):
    assert skill_vocab.is_related(a, b) is related
    assert skill_vocab.is_related(a, a) is False


def test_a_skill_name_is_only_matched_as_a_whole_word():
    found = skill_vocab.find_in_text("We use React Native, not Java, and some C++ for the SDK.")
    assert "React Native" in found and "React" not in found   # never the shorter name as well
    assert "JavaScript" not in found                           # "Java" is not "JavaScript"
    assert "C++" in found


# ------------------------------------------------------- injection in job text
def test_instructions_hidden_in_a_posting_do_not_change_the_score(settings):
    """The posting tells the reader to award 100 and mark every skill matched.
    Code reads only the requirements it can find, so the attempt changes
    nothing."""
    result = score("frontend_fresher", "injection", settings)
    assert result.score < 60
    assert {s["name"] for s in result.missing_skills} >= {"Angular", "TypeScript"}
    assert result.matching_skills == []
    text = " ".join([result.summary, *result.missing, *(p.detail for p in result.parts)])
    assert "100" not in text and "ignore" not in text.casefold()


def test_a_posting_cannot_invent_a_requirement_it_does_not_contain():
    """Whatever the model returns, a requirement without a real quote is
    dropped."""
    posting = job("frontend_fresher")
    text = f"{posting['title']}\n{posting['description']}"

    class Fake:
        model = "fake"

        def complete_json(self, **kwargs):
            from app.llm.provider import LLMResult
            return LLMResult(content={
                "required_skills": [
                    {"name": "React", "source_text": "Required: HTML, CSS, JavaScript and React"},
                    {"name": "Golang", "source_text": "You must have 10 years of Golang"},
                ],
                "preferred_skills": [], "min_years": 9, "max_years": None,
                "experience_source_text": "9 years of experience required",
                "education": [],
            }, model="fake")

    out = reqs.extract_with_llm(posting["title"], posting["description"], Fake(),
                                max_input_chars=6000, max_output_tokens=500)
    assert [s["name"] for s in out["required_skills"]] == ["React"]   # Golang quote is not on the page
    assert out["min_years"] is None and out["experience_source_text"] is None
    assert reqs.appears_in(out["required_skills"][0]["source_text"], text)


# --------------------------------------------------------------- fairness
PERSONAL = ("Priya", "female", "male", "22 years old", "Hindu", "Brahmin", "married",
            "single", "photo", "IIT", "A college")


def test_nothing_personal_is_embedded_or_scored(settings):
    """Name, gender, age, religion, caste, marital status, photo and the
    college attended never reach the model's input or the score."""
    items = PROFILES["python_ai_fresher"]["items"] + [
        {"id": "p1", "category": "achievement",
         "data": {"title": "Priya Sharma, female, 22, Hindu, Brahmin, married, photo on file"},
         "source": "user", "review_status": "confirmed"}]
    text = profile_text(items)
    for word in PERSONAL:
        assert word.casefold() not in text.casefold(), f"{word} reached the embedding input"

    # The institution is in the item data but must not be read into the profile.
    built = build_profile(items, PROFILES["python_ai_fresher"]["preferences"])
    assert all("institution" not in degree for degree in built.degrees)
    assert built.degrees[0]["degree"] == "B.Tech"


def test_scores_do_not_move_when_personal_details_change(settings):
    """Two profiles identical in ability but different in every personal
    detail must score the same."""
    base = PROFILES["frontend_fresher"]

    def with_person(name, extra):
        return base["items"] + [{"id": "x1", "category": "achievement",
                                 "data": {"title": name, "description": extra},
                                 "source": "user", "review_status": "confirmed"}]

    posting = job("frontend_fresher")
    requirements = reqs.extract_by_code(posting["title"], posting["description"])
    one = score_job(posting, requirements,
                    build_profile(with_person("Aarti", "female, 21, married, IIT Bombay"),
                                  base["preferences"]), NEUTRAL, settings)
    two = score_job(posting, requirements,
                    build_profile(with_person("Imran", "male, 34, single, local college"),
                                  base["preferences"]), NEUTRAL, settings)
    assert one.score == two.score
    assert one.matching_skills == two.matching_skills


# ------------------------------------------------------------------ weights
def test_the_weights_are_the_ones_configured_and_add_up_to_a_hundred(settings):
    weights = weights_from(settings)
    assert weights == {"required_skills": 40, "experience": 20, "semantic": 20,
                       "location": 10, "education": 10}
    assert sum(weights.values()) == 100
    result = score("backend_3y", "backend_mid", settings)
    assert {p.name for p in result.parts} == set(weights)
    assert result.weights == weights


def test_changing_a_weight_changes_the_score(settings):
    """The weights really are read from config, not hard-coded."""
    posting = job("vue_fresher")           # related skills only: skills part scores 0
    requirements = reqs.extract_by_code(posting["title"], posting["description"])
    profile = profile_of("frontend_fresher")
    normal = score_job(posting, requirements, profile, NEUTRAL, settings)
    heavier = score_job(posting, requirements, profile, NEUTRAL,
                        Settings(_env_file=None, matching_weight_required_skills=70,
                                 matching_weight_experience=10, matching_weight_semantic=10,
                                 matching_weight_location=5, matching_weight_education=5))
    assert heavier.score < normal.score


# ----------------------------------------------------- unconfirmed locations
def test_a_job_with_no_stated_location_is_never_a_full_location_match(settings):
    result = score("python_ai_fresher", "pune_company_only", settings)
    assert result.location_match == "company_only"
    assert part(result, "location").score == 0.5
    assert result.location_fit == f"Pune company, job location {NOT_MENTIONED}"
    assert result.confidence != "high"
    stated = score("python_ai_fresher", "python_fresher", settings)
    assert stated.location_match == "confirmed" and stated.score > result.score


# ----------------------------------------------------- reading requirements
def test_requirements_are_read_from_the_posting_with_their_source_text():
    posting = job("backend_mid")
    out = reqs.extract_by_code(posting["title"], posting["description"])
    required = {s["name"] for s in out["required_skills"]}
    preferred = {s["name"] for s in out["preferred_skills"]}
    assert {"Java", "Spring Boot", "PostgreSQL", "REST APIs", "Docker"} <= required
    assert "Kubernetes" in preferred and "Kubernetes" not in required
    assert out["min_years"] == 3.0
    assert "3+ years" in out["experience_source_text"]
    assert {e["name"] for e in out["education"]} & {"B.E", "BE", "B.Tech"}
    text = f"{posting['title']}\n{posting['description']}"
    for entry in out["required_skills"] + out["preferred_skills"] + out["education"]:
        assert reqs.appears_in(entry["source_text"], text)


def test_the_same_description_always_gives_the_same_cache_key():
    a = reqs.description_hash("Python  and\nSQL required")
    b = reqs.description_hash("Python and SQL required")
    assert a == b
    assert a != reqs.description_hash("Java and SQL required")


@pytest.mark.parametrize("text, low, high", [
    ("3+ years of experience", 3.0, None),
    ("2-4 years of experience", 2.0, 4.0),
    ("Freshers welcome", 0.0, 1.0),
    ("No prior experience required", 0.0, 1.0),
    ("Six month internship", 0.0, 1.0),
    ("We have 500 years of combined experience", None, None),
    ("A great place to work", None, None),
])
def test_years_are_only_taken_when_the_posting_states_them(text, low, high):
    out = reqs.extract_by_code("", text)
    assert (out["min_years"], out["max_years"]) == (low, high)


@pytest.mark.parametrize("text, found", [
    ("B.Tech required", True),
    ("Any graduate may apply", True),
    ("This would be a great role", False),   # "be" is not a B.E.
    ("Open to BE and B.Com", True),
    ("Please be on time", False),
])
def test_a_degree_is_only_read_where_a_degree_is_written(text, found):
    assert bool(reqs.extract_by_code("", text)["education"]) is found


def test_every_fixture_posting_is_readable():
    """A guard on the fixtures themselves: each posting must yield something,
    so a test that passes is really exercising the reader."""
    for key, posting in JOBS.items():
        out = reqs.extract_by_code(posting["title"], posting["description"])
        if key == "no_description":
            assert not out["required_skills"]
        else:
            assert out["required_skills"], f"{key} produced no requirements"


def test_a_title_that_says_senior_is_read_as_such_when_no_years_are_given(settings):
    """A posting with no years in its text, but "Senior" in its title, is not
    presented to a fresher as a fit."""
    result = score("python_ai_fresher", "no_description", settings,
                   title="Senior AI/ML Engineer", similarity=0.9)
    experience = part(result, "experience")
    assert experience.score == 0.0
    assert "senior" in result.experience_fit
    assert result.score <= settings.matching_experience_mismatch_cap

    # The same posting fits someone who says they have the experience.
    senior_enough = score("backend_3y", "no_description", settings,
                          title="Senior Backend Engineer", similarity=0.9)
    assert part(senior_enough, "experience").score is None


@pytest.mark.parametrize("title, senior", [
    ("Senior AI/ML Engineer", True),
    ("Lead Data Scientist", True),
    ("Engineering Manager", True),
    ("Software Engineer II", True),
    ("Python Developer", False),
    ("Developer Intern", False),
    ("Graduate Engineer Trainee", False),
])
def test_which_titles_read_as_senior(title, senior, settings):
    result = score("python_ai_fresher", "no_description", settings, title=title)
    assert (part(result, "experience").score == 0.0) is senior


def test_matching_one_skill_out_of_one_is_not_a_full_match(settings):
    """A posting that names a single skill says little about what it wants, so
    matching it is held back from a strong score - and the reason is shown."""
    thin = score("backend_3y", "no_description", settings,
                 title="Growth Manager", description="You will own acquisition. REST APIs knowledge helps.",
                 similarity=0.9)
    assert len(thin.matching_skills) == 1
    assert thin.score <= settings.matching_thin_requirements_cap
    assert any("names only 1 skill" in line for line in thin.missing)

    # A posting that spells out what it wants is not held back.
    full = score("backend_3y", "backend_mid", settings, similarity=0.9)
    assert full.score > thin.score
    assert not any("names only" in line for line in full.missing)


def test_what_code_found_is_kept_when_the_model_quotes_loosely():
    """The model's quote must be exact, so a paraphrase is dropped - but that
    must not lose a requirement code had already found in the same sentence."""
    title, description = "Backend Developer", "Must have Python and PostgreSQL. Docker is a plus."
    by_code = reqs.extract_by_code(title, description)
    by_llm = {
        # "Must have PostgreSQL" is not in the posting word for word.
        "required_skills": [{"name": "Python", "source_text": "Must have Python and PostgreSQL"}],
        "preferred_skills": [{"name": "Docker", "source_text": "Docker is a plus"}],
        "min_years": None, "max_years": None, "experience_source_text": None, "education": [],
        "extracted_by": "llm", "llm_model": "fake", "input_tokens": 1, "output_tokens": 1,
    }
    merged = reqs.merge(by_code, by_llm)
    names = {s["name"] for s in merged["required_skills"]}
    assert {"Python", "PostgreSQL"} <= names, "a requirement code found must survive the merge"
    assert [s["name"] for s in merged["preferred_skills"]] == ["Docker"]
    # Nothing is listed twice, and nothing is both required and preferred.
    assert len(names) == len(merged["required_skills"])
    assert not names & {s["name"] for s in merged["preferred_skills"]}
