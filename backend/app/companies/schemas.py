from pydantic import BaseModel


class Company(BaseModel):
    id: str
    name: str
    domain: str | None = None
    city: str | None = None
    area: str | None = None
    industry: str | None = None
    size_range: str | None = None
    size_verified: bool = False
    website: str | None = None
    careers_url: str | None = None
    ats_type: str | None = None
    ats_slug: str | None = None
    source_url: str | None = None
    last_verified_at: str | None = None


class CompanyContact(BaseModel):
    id: str
    company_id: str
    contact_type: str
    value: str
    contact_name: str | None = None
    source_url: str
    last_verified_at: str | None = None
