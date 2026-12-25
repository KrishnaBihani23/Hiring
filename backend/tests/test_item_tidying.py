"""Field fixes applied to LLM output after the code checks: technologies in
the role field, result words used as achievement titles, and Class X / XII
entries without a degree. Every fix may only move text that is in the resume."""

import pytest

from app.profile_items.categories import CATEGORIES, has_required, llm_output_schema, match_key, normalize
from app.resumes.ai_extraction import SYSTEM_PROMPT, tidy_item, verify_output
from tests.fake_llm import item, output

RESUME = """Kavya Iyer
Education: M.Sc. Mathematics - Example University, Mumbai (2022-2024), 8.1 CGPA
Class XII, Example Public School, Pune, 2021, 92%
Class X - 2019 - 95%
12th - Sample Junior College, Pune - 2018 - 88%
Projects: Rainfall Forecasting using ARIMA (Python)
Campus Canteen App - React Native, Firebase
Library Portal (Team lead) - Django
Winner, Sample Hackathon 2023 (team of 4)
2nd place - Demo Coding Contest 2022
University rank 3 in M.Sc. Mathematics
Smart India Hackathon 2023 - Finalist"""


def _verify(*items_by_category):
    lists: dict[str, list] = {}
    for category, raw in items_by_category:
        lists.setdefault(category, []).append(raw)
    return verify_output(output(**lists), RESUME)


def _only(result, category):
    found = [i for i in result.items if i.category == category]
    assert len(found) == 1, found
    return found[0]


def _all_values_in_resume(data: dict) -> None:
    text = normalize(RESUME)
    for value in data.values():
        for v in (value if isinstance(value, list) else [value]):
            assert not v or normalize(v) in text, f"invented value: {v!r}"


# --- Projects ---------------------------------------------------------------

def test_technology_in_role_moves_to_technologies():
    result = _verify(("project", item("project", "Rainfall Forecasting using ARIMA (Python)",
                                      name="Rainfall Forecasting using ARIMA", role="Python")))
    project = _only(result, "project")
    assert project.data["role"] == ""
    assert project.data["technologies"] == ["Python"]
    _all_values_in_resume(project.data)


def test_several_technologies_in_role_are_split_and_not_duplicated():
    result = _verify(("project", item("project", "Campus Canteen App - React Native, Firebase",
                                      name="Campus Canteen App", role="React Native, Firebase",
                                      technologies=["Firebase"])))
    project = _only(result, "project")
    assert project.data["role"] == ""
    assert project.data["technologies"] == ["Firebase", "React Native"]


def test_a_real_role_stays_in_role():
    result = _verify(("project", item("project", "Library Portal (Team lead) - Django",
                                      name="Library Portal", role="Team lead", technologies=["Django"])))
    project = _only(result, "project")
    assert project.data["role"] == "Team lead"
    assert project.data["technologies"] == ["Django"]


def test_role_not_in_resume_is_cleared_not_moved():
    result = _verify(("project", item("project", "Rainfall Forecasting using ARIMA (Python)",
                                      name="Rainfall Forecasting using ARIMA", role="TensorFlow")))
    project = _only(result, "project")
    assert project.data["role"] == "" and project.data["technologies"] == []
    assert result.fields_cleared == 1


# --- Achievements -----------------------------------------------------------

def test_result_word_as_title_becomes_result_and_event_becomes_title():
    # What gpt-4o-mini actually returned for the fresher sample.
    result = _verify(("achievement", item("achievement", "Winner, Sample Hackathon 2023 (team of 4)",
                                          title="Winner", date="2023",
                                          description="Sample Hackathon 2023 (team of 4)")))
    achievement = _only(result, "achievement")
    assert achievement.data["title"] == "Sample Hackathon 2023"
    assert achievement.data["result"] == "Winner"
    assert achievement.data["description"] == "team of 4"
    _all_values_in_resume(achievement.data)


def test_title_equal_to_result_never_repeats():
    result = _verify(("achievement", item("achievement", "Winner, Sample Hackathon 2023 (team of 4)",
                                          title="Winner", result="Winner")))
    achievement = _only(result, "achievement")
    assert normalize(achievement.data["title"]) != normalize(achievement.data["result"])
    assert achievement.data["title"].startswith("Sample Hackathon 2023")


@pytest.mark.parametrize("quote, title, expected_title, expected_result", [
    ("2nd place - Demo Coding Contest 2022", "2nd place", "Demo Coding Contest 2022", "2nd place"),
    ("Smart India Hackathon 2023 - Finalist", "Finalist", "Smart India Hackathon 2023", "Finalist"),
])
def test_result_at_start_or_end_of_the_line(quote, title, expected_title, expected_result):
    result = _verify(("achievement", item("achievement", quote, title=title)))
    achievement = _only(result, "achievement")
    assert (achievement.data["title"], achievement.data["result"]) == (expected_title, expected_result)


def test_a_correct_model_answer_is_left_alone():
    result = _verify(("achievement", item("achievement", "Winner, Sample Hackathon 2023 (team of 4)",
                                          title="Sample Hackathon 2023", result="Winner", date="2023")))
    achievement = _only(result, "achievement")
    assert achievement.data == {"title": "Sample Hackathon 2023", "result": "Winner", "date": "2023", "description": ""}


def test_bare_number_result_takes_its_wording_from_the_resume():
    # gpt-4o-mini returned result "3" for this line.
    result = _verify(("achievement", item("achievement", "University rank 3 in M.Sc. Mathematics",
                                          title="University rank 3 in M.Sc. Mathematics", result="3")))
    achievement = _only(result, "achievement")
    assert achievement.data["result"] == "rank 3"
    _all_values_in_resume(achievement.data)


def test_an_achievement_that_is_not_a_result_word_keeps_its_title():
    result = _verify(("achievement", item("achievement", "University rank 3 in M.Sc. Mathematics",
                                          title="University rank 3 in M.Sc. Mathematics")))
    assert _only(result, "achievement").data["title"] == "University rank 3 in M.Sc. Mathematics"


# --- Class X / XII ----------------------------------------------------------

def test_class_xii_entry_gets_its_level_as_degree_from_the_quote():
    result = _verify(("education", item("education", "Class XII, Example Public School, Pune, 2021, 92%",
                                        institution="Example Public School", end_date="2021", grade="92%")))
    education = _only(result, "education")
    assert education.data["degree"] == "Class XII"
    _all_values_in_resume(education.data)


def test_class_x_entry_without_school_or_degree_name_is_kept():
    result = _verify(("education", item("education", "Class X - 2019 - 95%", end_date="2019", grade="95%")))
    education = _only(result, "education")
    assert education.data["degree"] == "Class X"
    assert education.data["institution"] == ""
    assert result.items_dropped == 0


def test_education_with_neither_school_nor_level_is_still_dropped():
    result = _verify(("education", item("education", "Kavya Iyer", end_date="2021")))
    assert result.items == [] and result.items_dropped == 1


def test_class_x_and_xii_from_the_same_school_are_different_items():
    edu = CATEGORIES["education"]
    x = {"institution": "Example Public School", "degree": "Class X"}
    xii = {"institution": "Example Public School", "degree": "Class XII"}
    btech = {"institution": "Example Public School", "degree": "B.Tech"}
    be = {"institution": "Example Public School", "degree": "B.E."}
    assert match_key(edu, x) != match_key(edu, xii)
    assert match_key(edu, btech) == match_key(edu, be)  # a changed degree is still shown as a difference
    assert match_key(edu, {"degree": "12th"}) != match_key(edu, {"degree": "Class X"})


def test_12th_and_hsc_spellings_are_recognised():
    result = _verify(("education", item("education", "12th - Sample Junior College, Pune - 2018 - 88%",
                                        institution="Sample Junior College", grade="88%")))
    assert _only(result, "education").data["degree"] == "12th"


def test_manual_education_needs_school_or_degree():
    edu = CATEGORIES["education"]
    assert has_required(edu, {"degree": "Class X"})
    assert has_required(edu, {"institution": "Example Public School"})
    assert not has_required(edu, {"grade": "95%"})


# --- Prompt and schema ------------------------------------------------------

def test_schema_tells_the_model_where_fields_go_and_stays_strict():
    schema = llm_output_schema()
    project = schema["properties"]["projects"]["items"]
    achievement = schema["properties"]["achievements"]["items"]
    assert "technologies" in project["properties"]["role"]["description"]
    assert "result" in achievement["properties"] and achievement["required"] == list(achievement["properties"])
    assert "Class XII" in schema["properties"]["education"]["items"]["properties"]["degree"]["description"]
    assert "Class X and Class XII" in SYSTEM_PROMPT


def test_tidy_never_invents_text():
    # Directly: nothing outside the given values / quote may appear.
    data = tidy_item("achievement", {"title": "Winner", "result": "", "date": "", "description": ""}, "Winner")
    assert data["title"] == "Winner" and data["result"] == ""  # nothing else to use: left as it is
