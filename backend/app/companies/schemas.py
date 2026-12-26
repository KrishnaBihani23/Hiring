from pydantic import BaseModel, computed_field

from app.discovery.queries import INDUSTRIES


class CompanyContact(BaseModel):
    id: str
    company_id: str
    contact_type: str  # email | phone | contact_form
    purpose: str = "general"  # hiring | general
    value: str
    contact_name: str | None = None
    source_url: str
    last_verified_at: str | None = None


class Company(BaseModel):
    id: str
    name: str
    domain: str | None = None
    city: str | None = None
    area: str | None = None
    industry: str | None = None
    company_type: str = "unknown"
    company_type_evidence: str | None = None
    company_type_source_url: str | None = None
    size_range: str | None = None
    size_verified: bool = False
    size_evidence: str | None = None
    size_source_url: str | None = None
    description: str | None = None
    website: str | None = None
    careers_url: str | None = None
    contact_form_url: str | None = None
    ats_type: str | None = None
    ats_slug: str | None = None
    source_url: str | None = None
    pune_evidence_url: str | None = None
    pune_evidence_text: str | None = None
    last_verified_at: str | None = None
    last_checked_at: str | None = None

    @computed_field
    @property
    def industry_label(self) -> str | None:
        return INDUSTRIES[self.industry][0] if self.industry in INDUSTRIES else None

    @computed_field
    @property
    def size_label(self) -> str:
        if self.size_verified and self.size_range:
            return f"{self.size_range} employees"
        return "Size not confirmed"

    @computed_field
    @property
    def company_type_label(self) -> str | None:
        return {"training_institute": "Training institute",
                "staffing_agency": "Staffing agency",
                "employer": "Employer"}.get(self.company_type)


class CompanyCard(Company):
    contacts: list[CompanyContact] = []
    open_jobs: int = 0

    @computed_field
    @property
    def hr_emails(self) -> list[str]:
        return [c.value for c in self.contacts if c.contact_type == "email" and c.purpose == "hiring"]
