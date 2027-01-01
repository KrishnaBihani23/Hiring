from app.jobs import synonyms


def test_common_synonyms_are_found_as_whole_words():
    assert set(synonyms.expand("machine learning jobs")) >= {"ml", "ai/ml", "ai ml"}
    assert set(synonyms.expand("ml jobs")) >= {"machine learning", "ai/ml", "ai ml"}
    assert set(synonyms.expand("front-end developer")) >= {"frontend", "front end"}
    assert set(synonyms.expand("frontend developer")) >= {"front-end", "front end"}


def test_a_synonym_is_not_found_as_a_stray_substring():
    """"ui" must not match inside an unrelated word like "quietgearssample",
    and "ai" must not match inside "pain point" - a real regression: a
    one-word company-name search returned nothing because it was silently
    ANDed with an unrelated synonym's extra terms."""
    assert synonyms.expand("quietgearssample") == []
    assert synonyms.expand("maintenance engineer") == []
    assert synonyms.expand("pain point analysis") == []


def test_already_present_words_are_not_returned_again():
    out = synonyms.expand("machine learning")
    assert "machine learning" not in out
    assert "ml" in out
