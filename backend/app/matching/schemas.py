from typing import Literal

from pydantic import BaseModel


class MatchReason(BaseModel):
    """One part of the score. `score` is null when that part could not be
    judged: it is then left out of the score, not counted as zero."""

    part: str
    score: float | None = None
    detail: str
    evidence: list[str] = []


class JobMatch(BaseModel):
    id: str
    user_id: str
    job_id: str
    score: float | None = None
    confidence: Literal["high", "medium", "low"] = "low"
    location_match: Literal["confirmed", "company_only", "none", "unknown"] = "unknown"
    reasons: list[MatchReason] = []
    missing_information: list[str] = []
    computed_at: str | None = None
    created_at: str | None = None


class MatchedJob(JobMatch):
    """A match with the job it belongs to, for the Matches page."""

    job: dict | None = None


class MatchRunSummary(BaseModel):
    jobs_scored: int
    has_profile: bool
    has_preferences: bool
    confidence: dict[str, int]
    location_match: dict[str, int]
    computed_at: str
