from typing import Literal

from pydantic import BaseModel, field_validator

from app.matching.engine import SCORE_MEANING


class MatchReason(BaseModel):
    """One part of the score. `score` is null when that part could not be
    judged: it is then left out of the score, not counted as zero."""

    part: str
    score: float | None = None
    detail: str
    evidence: list[dict] = []

    @field_validator("evidence", mode="before")
    @classmethod
    def accept_older_rows(cls, value):
        """Rows saved by an earlier version of the scoring kept evidence as
        plain strings. They are read as `{"name": ...}` rather than failing the
        whole request, so one old row cannot take the page down."""
        if not isinstance(value, list):
            return []
        return [item if isinstance(item, dict) else {"name": str(item)} for item in value]


class MatchingSkill(BaseModel):
    """A skill the posting asks for and the profile holds, linked to both."""

    name: str
    as_written: str | None = None
    profile_item_id: str | None = None
    source_text: str | None = None


class MissingSkill(BaseModel):
    name: str
    source_text: str | None = None


class RelatedSkill(BaseModel):
    """A skill the posting asks for that is only *related* to one the user has.
    It is never counted as the skill itself."""

    name: str
    you_have: list[str] = []
    profile_item_id: str | None = None
    source_text: str | None = None


class JobMatch(BaseModel):
    id: str
    user_id: str
    job_id: str
    score: float | None = None
    confidence: Literal["high", "medium", "low"] = "low"
    location_match: Literal["confirmed", "company_only", "none", "unknown"] = "unknown"
    location_fit: str | None = None
    experience_fit: str | None = None
    role_fit: Literal["exact", "related", "unrelated", "unknown"] | None = None
    role_family: str | None = None
    senior_for_fresher: bool = False
    matching_skills: list[MatchingSkill] = []
    missing_skills: list[MissingSkill] = []
    related_skills: list[RelatedSkill] = []
    summary: str | None = None
    semantic_similarity: float | None = None
    weights: dict[str, int] = {}
    reasons: list[MatchReason] = []
    missing_information: list[str] = []
    embedding_model: str | None = None
    not_interested: bool = False
    computed_at: str | None = None
    created_at: str | None = None
    score_meaning: str = SCORE_MEANING


class MatchedJob(JobMatch):
    """A match with the job it belongs to, for the Matches and Jobs pages."""

    job: dict | None = None


class Recommendations(BaseModel):
    """What to put in front of the user, and what is only nearly ready.

    `needs_roles` is true when they have saved no roles: nothing is
    recommended until they say what work they want.
    """

    needs_roles: bool
    recommended: list[MatchedJob] = []
    not_enough_details: list[MatchedJob] = []
    families: list[str] = []
    message: str | None = None


class MatchRunSummary(BaseModel):
    jobs_considered: int
    jobs_filtered_out: int
    jobs_scored: int
    shortlisted: int
    read_by_llm: int
    read_from_cache: int
    read_by_code: int
    llm_input_tokens: int
    llm_output_tokens: int
    jobs_embedded: int
    profile_embedded: bool
    budget_stopped: str | None = None
    seconds: float
    confidence: dict[str, int]
    location_match: dict[str, int]
    role_fit: dict[str, int]
    roles_from_code: int
    roles_from_llm: int
    roles_from_cache: int
    roles_unknown: int
    embedding_model: str
    weights: dict[str, int]
    score_meaning: str = SCORE_MEANING
