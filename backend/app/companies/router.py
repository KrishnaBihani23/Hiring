from uuid import UUID
"""Companies module.

Read-only for logged-in users via this API. Writes are not exposed here -
only backend/internal processes (not built today) write to these tables,
per the companies RLS policies.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.db import first_or_none
from app.core.security import get_current_user_id
from app.core.supabase_client import get_service_client
from app.companies.schemas import Company, CompanyContact

router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("", response_model=list[Company])
def list_companies(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    client = get_service_client()
    result = client.table("companies").select("*").order("name").execute()
    return result.data or []


@router.get("/{company_id}", response_model=Company)
def get_company(company_id: UUID, user_id: str = Depends(get_current_user_id)) -> dict:
    company_id = str(company_id)
    client = get_service_client()
    row = first_or_none(client.table("companies").select("*").eq("id", company_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return row


@router.get("/{company_id}/contacts", response_model=list[CompanyContact])
def list_company_contacts(company_id: UUID, user_id: str = Depends(get_current_user_id)) -> list[dict]:
    company_id = str(company_id)
    client = get_service_client()
    result = client.table("company_contacts").select("*").eq("company_id", company_id).execute()
    return result.data or []
