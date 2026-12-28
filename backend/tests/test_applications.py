"""The application tracker's rules without a database: Indian time, snapshots,
what counts as upcoming, and the status list."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.applications import service


def test_the_statuses_are_the_ten_that_were_asked_for():
    assert service.STATUSES == ("saved", "preparing", "ready_to_apply", "applied", "assessment",
                                "interview", "offer", "selected", "rejected", "withdrawn")
    assert set(service.STATUS_LABELS) == set(service.STATUSES)
    assert service.CLOSED_STATUSES == ("selected", "rejected", "withdrawn")


# --------------------------------------------------------- Indian time
@pytest.mark.parametrize("utc, ist", [
    ("2026-12-28T19:00:00Z", "2026-12-29 00:30"),   # evening UTC is the next day in India
    ("2026-12-28T18:29:00Z", "2026-12-28 23:59"),   # the last minute of the same Indian day
    ("2026-01-01T00:00:00Z", "2026-01-01 05:30"),
])
def test_a_moment_is_read_in_indian_time(utc, ist):
    assert service.to_ist(utc).strftime("%Y-%m-%d %H:%M") == ist


def test_india_keeps_one_offset_all_year():
    """No daylight saving, so a summer date and a winter date read the same."""
    for moment in ("2026-06-15T12:00:00Z", "2026-12-15T12:00:00Z"):
        assert service.to_ist(moment).utcoffset() == timedelta(hours=5, minutes=30)


def test_a_naive_time_is_read_as_utc_not_as_local():
    assert service.to_ist(datetime(2026, 12, 28, 19, 0)).strftime("%H:%M") == "00:30"


def test_today_is_todays_date_in_india():
    assert service.today_ist() == datetime.now(service.IST).date()


# ------------------------------------------------------------ snapshots
def test_the_job_is_copied_as_it_reads_now():
    job = {"id": "j1", "title": "Backend Developer", "company_name": "Acme", "location": "Pune",
           "cities": ["pune"], "experience_level": "fresher", "role_family": "backend",
           "description": "x" * 9000, "apply_url": "https://acme.test/apply", "status": "open"}
    snapshot = service.job_snapshot(job)
    assert snapshot["title"] == "Backend Developer" and snapshot["company_name"] == "Acme"
    assert snapshot["job_id"] == "j1" and snapshot["saved_at"]
    assert len(snapshot["description"]) == 4000, "the description is trimmed, not copied whole"
    # Nothing that was absent is invented.
    assert "salary" not in snapshot

    row = service.row_for_job("u1", job, status="saved")
    assert row["job_title"] == "Backend Developer"
    assert row["job_url"] == "https://acme.test/apply"
    assert row["status"] == "saved" and row["source"] == "job"


# ----------------------------------------------------- what is upcoming
def _app(**over) -> dict:
    row = {"id": "a1", "status": "applied", "interview_at": None, "follow_up_on": None}
    row.update(over)
    return row


def test_interviews_and_follow_ups_are_read_against_the_indian_day():
    today = service.today_ist()
    rows = [
        _app(id="soon", status="interview",
             interview_at=f"{today + timedelta(days=2)}T04:30:00+00:00"),
        _app(id="far", status="interview",
             interview_at=f"{today + timedelta(days=20)}T04:30:00+00:00"),
        _app(id="due", follow_up_on=(today + timedelta(days=1)).isoformat()),
        _app(id="late", follow_up_on=(today - timedelta(days=3)).isoformat()),
        _app(id="closed", status="rejected", follow_up_on=today.isoformat(),
             interview_at=f"{today}T04:30:00+00:00"),
    ]
    out = service.upcoming(rows)
    assert [a["id"] for a in out["interviews"]] == ["soon"]
    assert [a["id"] for a in out["follow_ups"]] == ["due"]
    assert [a["id"] for a in out["overdue"]] == ["late"]
    # A finished application is never chased.
    assert all(a["id"] != "closed" for group in out.values() for a in group)


def test_an_interview_late_tonight_in_india_still_counts_as_this_week():
    """19:00 UTC is 00:30 the next day in India: it must be read as that day."""
    today = service.today_ist()
    row = _app(id="tonight", status="interview",
               interview_at=f"{today + timedelta(days=6)}T19:00:00+00:00")
    # In India that is day 7, still inside the week.
    assert [a["id"] for a in service.upcoming([row], days=7)["interviews"]] == ["tonight"]


def test_counts_separate_what_is_still_going_from_what_is_finished():
    rows = [_app(status="applied"), _app(status="interview"), _app(status="rejected"),
            _app(status="selected"), _app(status="saved")]
    out = service.counts(rows)
    assert out["total"] == 5 and out["active"] == 3 and out["closed"] == 2
    assert out["by_status"]["applied"] == 1 and out["by_status"]["rejected"] == 1
    assert set(out["by_status"]) == set(service.STATUSES), "every status is counted, even at zero"
