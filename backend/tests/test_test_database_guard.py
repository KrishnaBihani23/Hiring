"""The suite must never run against the dev or a cloud database.

These checks need no services: they prove the guard rejects the wrong
target before any test touches data.
"""

import pytest

from tests.local_supabase import DEV_SUPABASE_URL, WrongDatabase, assert_test_database


@pytest.mark.parametrize("url, reason", [
    (DEV_SUPABASE_URL, "the dev stack"),
    ("http://127.0.0.1:54321", "the dev stack by address"),
    ("http://127.0.0.1:54322", "the dev database port"),
    ("https://jtgthvbtnocnvkzwplyq.supabase.co", "a cloud project"),
    ("https://example.supabase.co", "any cloud project"),
    ("http://192.168.1.10:54421", "another machine"),
    ("http://127.0.0.1", "no port given"),
])
def test_tests_refuse_to_run_against_dev_or_cloud(url, reason):
    with pytest.raises(WrongDatabase):
        assert_test_database(url)


def test_a_local_test_port_still_needs_the_marker(monkeypatch):
    """A local port alone is not enough: the database has to say it is the
    throwaway test database, which dev and cloud databases never do."""
    import httpx

    import tests.local_supabase as local

    class Empty:
        status_code = 200

        @staticmethod
        def json():
            return []

    monkeypatch.setattr(local.httpx, "get", lambda *a, **k: Empty())
    with pytest.raises(WrongDatabase, match="not marked as the test database"):
        assert_test_database("http://127.0.0.1:54421")
    assert httpx  # the real client is untouched for other tests
