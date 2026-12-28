"""The application tracker.

Two ideas shape this:

* **The record outlives the posting.** When an application is added, the job as
  it reads at that moment is copied onto the row, so the record still makes
  sense after the job closes, changes or is deleted.
* **The history is not the user's to rewrite.** Every status change is written
  to application_events by a database trigger, so it is recorded whoever makes
  the change; the user can read it but has no policy to change or delete it. It
  goes when the application or the account goes.

Dates are handled in Indian time: a deadline or a follow-up is a day as the
user sees it in India, not a day in UTC.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

# India keeps one offset all year, so a fixed one is exactly right.
IST = timezone(timedelta(hours=5, minutes=30), name="IST")

STATUSES = ("saved", "preparing", "ready_to_apply", "applied", "assessment", "interview",
            "offer", "selected", "rejected", "withdrawn")

# Statuses that mean the application is finished, for counting and the board.
CLOSED_STATUSES = ("selected", "rejected", "withdrawn")
# The status set when the user confirms they applied.
APPLIED = "applied"

STATUS_LABELS = {
    "saved": "Saved", "preparing": "Preparing", "ready_to_apply": "Ready to apply",
    "applied": "Applied", "assessment": "Assessment", "interview": "Interview",
    "offer": "Offer", "selected": "Selected", "rejected": "Rejected", "withdrawn": "Withdrawn",
}

SNAPSHOT_FIELDS = ("title", "company_name", "location", "cities", "location_confirmed", "is_remote",
                   "employment_type", "experience_level", "experience_evidence", "department",
                   "salary", "job_url", "apply_url", "posted_at", "source", "role_family",
                   "description")


def today_ist() -> date:
    """The date it is in India right now."""
    return datetime.now(IST).date()


def to_ist(moment: str | datetime | None) -> datetime | None:
    if moment is None:
        return None
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST)


def job_snapshot(job: dict) -> dict:
    """The job as it reads now, kept with the application.

    Only what a person needs to recognise the role later; the description is
    trimmed, because this is a record, not a copy of the posting.
    """
    snapshot = {field: job.get(field) for field in SNAPSHOT_FIELDS if job.get(field) is not None}
    if isinstance(snapshot.get("description"), str):
        snapshot["description"] = snapshot["description"][:4000]
    snapshot["job_id"] = job.get("id")
    snapshot["saved_at"] = datetime.now(timezone.utc).isoformat()
    return snapshot


def row_for_job(user_id: str, job: dict, *, status: str, source: str = "job") -> dict:
    return {
        "user_id": user_id, "job_id": job.get("id"), "status": status, "source": source,
        "company_id": job.get("company_id"), "company_name": job.get("company_name"),
        "job_title": job.get("title"), "job_url": job.get("apply_url") or job.get("job_url"),
        "job_snapshot": job_snapshot(job),
    }


def upcoming(applications: list[dict], *, days: int = 7) -> dict:
    """What needs attention: interviews coming up and follow-ups due.

    Both are read in Indian time, so "today" means today where the user is.
    """
    now = datetime.now(IST)
    today = now.date()
    horizon = today + timedelta(days=days)
    interviews, follow_ups, overdue = [], [], []
    for application in applications:
        if application.get("status") in CLOSED_STATUSES:
            continue
        moment = to_ist(application.get("interview_at"))
        if moment and today <= moment.date() <= horizon:
            interviews.append(application)
        follow_up = application.get("follow_up_on")
        if follow_up:
            due = date.fromisoformat(follow_up) if isinstance(follow_up, str) else follow_up
            if due < today:
                overdue.append(application)
            elif due <= horizon:
                follow_ups.append(application)
    interviews.sort(key=lambda a: a.get("interview_at") or "")
    follow_ups.sort(key=lambda a: a.get("follow_up_on") or "")
    overdue.sort(key=lambda a: a.get("follow_up_on") or "")
    return {"interviews": interviews, "follow_ups": follow_ups, "overdue": overdue}


def counts(applications: list[dict]) -> dict:
    """How many applications sit in each status, plus a few useful totals."""
    by_status = {status: 0 for status in STATUSES}
    for application in applications:
        status = application.get("status")
        if status in by_status:
            by_status[status] += 1
    active = sum(count for status, count in by_status.items() if status not in CLOSED_STATUSES)
    return {"by_status": by_status, "total": len(applications), "active": active,
            "closed": len(applications) - active}
