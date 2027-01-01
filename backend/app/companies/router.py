"""Companies: read-only for logged-in users. Only companies whose Pune office
was confirmed on their own website ("verified") are listed. Discovery and
rechecks (the only writers) run in the backend - see app/discovery."""

import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.db import fetch_all, first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.companies.schemas import CompanyCard, CompanyContact
from app.discovery.queries import SIZE_GROUPS

router = APIRouter(prefix="/companies", tags=["companies"])

MAX_COMPANIES = 300


def _chunks(values: list[str], size: int = 100):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def count_open_jobs(client, company_ids: list[str]) -> dict[str, int]:
    counts: dict[str, int] = dict.fromkeys(company_ids, 0)
    for chunk in _chunks(company_ids):
        rows = client.table("jobs").select("company_id").in_("company_id", chunk) \
            .is_("owner_user_id", "null").eq("status", "open").execute().data or []
        for row in rows:
            counts[row["company_id"]] += 1
    return counts


def attach_details(client, companies: list[dict]) -> list[dict]:
    ids = [c["id"] for c in companies]
    contacts: dict[str, list[dict]] = {i: [] for i in ids}
    for chunk in _chunks(ids):
        for row in client.table("company_contacts").select("*").in_("company_id", chunk).execute().data or []:
            contacts[row["company_id"]].append(row)
    open_jobs = count_open_jobs(client, ids)
    order = {"hiring": 0, "general": 1}
    for company in companies:
        company["contacts"] = sorted(contacts[company["id"]],
                                     key=lambda c: (order.get(c["purpose"], 2), c["contact_type"] != "email", c["value"]))
        company["open_jobs"] = open_jobs[company["id"]]
    return companies


@router.get("", response_model=list[CompanyCard])
def list_companies(
    city: str | None = Query(None, max_length=40),
    area: str | None = Query(None, max_length=60),
    industry: str | None = Query(None, max_length=40),
    size: Literal["small", "medium", "large", "unconfirmed"] | None = None,
    q: str | None = Query(None, max_length=80),
    with_hr_email: bool = False,
    company_type: Literal["employer", "training_institute", "staffing_agency", "unknown"] | None = None,
    include_training: bool = False,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    client = get_service_client()
    query = client.table("companies").select("*").eq("status", "verified")
    if company_type:
        query = query.eq("company_type", company_type)
    elif not include_training:
        # Training institutes sell courses rather than hire; hidden unless asked for.
        query = query.neq("company_type", "training_institute")
    if city:
        query = query.eq("city", city)
    if area:
        query = query.eq("area", area)
    if industry:
        query = query.eq("industry", industry)
    if size == "unconfirmed":
        query = query.eq("size_verified", False)
    elif size:
        query = query.eq("size_verified", True).in_("size_range", SIZE_GROUPS[size])
    if q:
        cleaned = re.sub(r"[^\w\s.&-]", " ", q).strip()
        if cleaned:
            query = query.ilike("name", f"%{cleaned}%")
    companies = query.order("name").limit(MAX_COMPANIES).execute().data or []
    companies = attach_details(client, companies)
    if with_hr_email:
        companies = [c for c in companies
                     if any(x["contact_type"] == "email" and x["purpose"] == "hiring" for x in c["contacts"])]
    return companies


@router.get("/filters")
def filters(user_id: str = Depends(get_current_user_id)) -> dict:
    """Areas and industries that verified companies actually have."""
    client = get_service_client()
    rows = fetch_all(lambda start, end:
        client.table("companies").select("city,area,industry,company_type")
        .eq("status", "verified").range(start, end))
    return {
        "cities": sorted({r["city"] for r in rows if r.get("city")}),
        "areas": sorted({r["area"] for r in rows if r.get("area")}),
        "industries": sorted({r["industry"] for r in rows if r.get("industry")}),
        "company_types": sorted({r["company_type"] for r in rows if r.get("company_type")}),
        "training_institutes": sum(1 for r in rows if r.get("company_type") == "training_institute"),
    }


@router.get("/{company_id}", response_model=CompanyCard)
def get_company(company_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    client = get_service_client()
    row = first_or_none(client.table("companies").select("*").eq("id", str(company_id)).eq("status", "verified"))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return attach_details(client, [row])[0]


@router.get("/{company_id}/contacts", response_model=list[CompanyContact])
def list_company_contacts(company_id: UUID, user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    if not first_or_none(client.table("companies").select("id").eq("id", str(company_id)).eq("status", "verified")):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return client.table("company_contacts").select("*").eq("company_id", str(company_id)).execute().data or []
