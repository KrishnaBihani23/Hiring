from app.resumes.contacts import EMAIL_PLACEHOLDER, PHONE_PLACEHOLDER, find_contacts, redact_contacts

TEXT = """Ananya Rao
Email: ananya.rao.sample@example.com | Phone: +91 98765 43210
Alt: 91234-56789, office 080-2345 6789
linkedin.com/in/ananya-rao-sample | https://github.com/ananya-sample.
B.Tech 2021 - 2025 | CGPA: 8.6/10 | 2019-2023 | Roll no 20211234 | 92%
Visit www.example-portfolio.dev, or mailto:other.person@example.org
"""


def test_contacts_are_found_by_code():
    contacts = find_contacts(TEXT)
    assert contacts["emails"] == ["ananya.rao.sample@example.com", "other.person@example.org"]
    assert "+91 98765 43210" in contacts["phones"]
    assert "91234-56789" in contacts["phones"]
    assert "080-2345 6789" in contacts["phones"]
    assert "linkedin.com/in/ananya-rao-sample" in contacts["links"]
    assert "https://github.com/ananya-sample" in contacts["links"]
    assert "www.example-portfolio.dev" in contacts["links"]


def test_years_scores_and_roll_numbers_are_not_phone_numbers():
    phones = find_contacts(TEXT)["phones"]
    for not_a_phone in ("2021 - 2025", "2019-2023", "20211234", "8.6/10"):
        assert all(not_a_phone not in phone for phone in phones), phones
    assert len(phones) == 3


def test_email_and_phone_are_removed_before_the_llm_sees_the_text():
    redacted = redact_contacts(TEXT)
    for secret in ("ananya.rao.sample@example.com", "other.person@example.org", "98765 43210", "91234-56789", "2345 6789"):
        assert secret not in redacted
    assert redacted.count(EMAIL_PLACEHOLDER) == 2
    assert redacted.count(PHONE_PLACEHOLDER) == 3
    # Everything else is untouched, including links, dates and grades.
    assert "github.com/ananya-sample" in redacted
    assert "2021 - 2025 | CGPA: 8.6/10 | 2019-2023" in redacted
