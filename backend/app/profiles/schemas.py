from typing import Literal

from pydantic import BaseModel, Field, field_validator

WorkMode = Literal["onsite", "remote", "hybrid"]
JobType = Literal["full_time", "internship", "part_time", "contract", "apprenticeship"]
ExperienceLevel = Literal["fresher", "0-1", "1-3", "3-5", "5+"]


def _clean_list(values: list[str], limit: int = 20, max_len: int = 100) -> list[str]:
    out: list[str] = []
    for value in values:
        value = value.strip()[:max_len]
        if value and value.lower() not in (v.lower() for v in out):
            out.append(value)
    return out[:limit]


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    contact_email: str | None = Field(default=None, max_length=254)
    location: str | None = Field(default=None, max_length=200)
    headline: str | None = Field(default=None, max_length=300)
    years_experience: int | None = Field(default=None, ge=0, le=60)
    links: list[str] | None = Field(default=None, max_length=10)

    @field_validator("links")
    @classmethod
    def _links(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _clean_list(value, limit=10, max_len=300)


class Profile(BaseModel):
    id: str
    user_id: str
    full_name: str | None = None
    phone: str | None = None
    contact_email: str | None = None
    location: str | None = None
    headline: str | None = None
    years_experience: int | None = None
    links: list[str] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class JobPreferencesUpdate(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=20)
    locations: list[str] = Field(default_factory=list, max_length=20)
    work_modes: list[WorkMode] = Field(default_factory=list)
    job_types: list[JobType] = Field(default_factory=list)
    experience_level: ExperienceLevel | None = None
    expected_salary_min: int | None = Field(default=None, ge=0, le=100_000_000)
    expected_salary_max: int | None = Field(default=None, ge=0, le=100_000_000)
    salary_currency: Literal["INR"] = "INR"
    salary_period: Literal["yearly", "monthly"] = "yearly"

    @field_validator("roles", "locations")
    @classmethod
    def _lists(cls, value: list[str]) -> list[str]:
        return _clean_list(value)

    @field_validator("work_modes", "job_types")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class JobPreferences(JobPreferencesUpdate):
    id: str | None = None
    user_id: str | None = None
    updated_at: str | None = None
