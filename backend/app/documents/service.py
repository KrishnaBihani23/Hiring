"""Creating a tailored document for one user and one job.

Spends the **user** AI budget, never a background one. The job text is treated
as data. The person's email, phone and address are added by code after the
model has been and gone.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.budget import USER, claim_llm_budget, llm_cost
from app.core.config import Settings
from app.documents import builder
from app.llm.provider import LLMError
from app.matching.service import requirements_for

logger = logging.getLogger("app.documents")

JOB_COLUMNS = ("id,title,company_id,company_name,description,cities,location,employment_type,"
               "experience_level,status,owner_user_id")


class BudgetSpent(RuntimeError):
    """The user's daily AI budget is used up."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class NothingToUse(RuntimeError):
    """No confirmed profile items, so there is nothing to build from."""


class AIUnavailable(RuntimeError):
    """The model could not be reached. The document is built from the profile
    as written."""


@dataclass
class BuildResult:
    blocks: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)
    missing_skills: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    needs_user_input: list[dict] = field(default_factory=list)
    advice: list[str] = field(default_factory=list)
    attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str | None = None
    ai_used: bool = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def job_for(client, user_id: str, job_id: str) -> dict | None:
    rows = client.table("jobs").select(JOB_COLUMNS).eq("id", job_id) \
        .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}").limit(1).execute().data
    return rows[0] if rows else None


def profile_for(client, user_id: str) -> tuple[dict, dict, list[dict]]:
    """The user's basic details, their contact details, and the items that may
    be used (confirmed or entered by them)."""
    profiles = client.table("profiles").select("full_name,phone,location") \
        .eq("user_id", user_id).limit(1).execute().data
    resumes = client.table("resumes").select("id,extracted_contact,created_at") \
        .eq("user_id", user_id).order("created_at", desc=True).limit(1).execute().data
    items = client.table("profile_items").select("id,category,data,source,source_text,review_status") \
        .eq("user_id", user_id).limit(500).execute().data or []
    contact = (resumes[0].get("extracted_contact") or {}) if resumes else {}
    return (profiles[0] if profiles else {}), contact, builder.usable_items(items)


def _ask(provider, settings: Settings, items, job, requirements, questions, *, note: str = ""):
    system = builder.SYSTEM_PROMPT + (f"\n\n{note}" if note else "")
    return provider.complete_json(
        system=system,
        user=builder.build_user_message(items, job, requirements, questions),
        schema_name=builder.SCHEMA_NAME, schema=builder.OUTPUT_SCHEMA,
        max_output_tokens=settings.documents_llm_max_output_tokens)


def build(client, settings: Settings, user_id: str, job: dict, *, kind: str,
          provider=None) -> BuildResult:
    """Builds one document. Asks the model once, and once more if lines were
    thrown out; after that the profile's own wording is used."""
    profile, contact, items = profile_for(client, user_id)
    if not items:
        raise NothingToUse("no confirmed profile items")

    requirements = requirements_for(client, settings, job)
    result = BuildResult()
    result.missing_skills = builder.missing_skills_for(
        requirements, builder.profile_skill_names(items))
    result.needs_user_input = [dict(q, answer="") for q in builder.USER_INPUT_QUESTIONS]
    categories = {item.get("category") for item in items}
    if not (categories & {"experience", "internship", "project"}):
        # Nothing here is reworded into a generic "experienced professional"
        # line to fill the gap - the resume stays honest and short, and the
        # person is told directly what would make it stronger.
        result.advice.append(
            "Your profile has no work experience, internship or project yet. Add at least one - "
            "even a college project or a short internship - so this resume has something concrete "
            "to show beyond skills and education.")
    if not categories & {"achievement", "certification"}:
        result.advice.append(
            "No achievements or certifications are on your profile. Adding one, if you have any, "
            "can help this resume stand out.")

    content: dict = {}
    if provider is not None:
        estimate = settings.documents_llm_max_input_chars // 4
        for attempt in (1, 2):
            refused = claim_llm_budget(client, settings, USER, estimate,
                                       settings.documents_llm_max_output_tokens)
            if refused:
                if attempt == 1:
                    raise BudgetSpent(refused)
                break
            note = ("Your previous answer had lines that claimed things the profile item did not "
                    "say, so they were thrown away. Stay inside each item's own words."
                    if attempt == 2 else "")
            try:
                answer = _ask(provider, settings, items, job, requirements,
                              builder.COMMON_QUESTIONS, note=note)
            except LLMError as exc:
                logger.info("document_llm_failed", extra={"code": exc.code})
                if attempt == 1:
                    raise AIUnavailable(exc.code) from None
                break
            result.attempts = attempt
            result.input_tokens += answer.input_tokens
            result.output_tokens += answer.output_tokens
            result.model = answer.model or result.model
            result.ai_used = True
            content = answer.content if isinstance(answer.content, dict) else {}
            accepted, rejected = builder.assemble(content, items, kind=kind, job=job)
            result.rejected = rejected
            if not rejected or attempt == 2:
                break
        result.cost_usd = llm_cost(settings, result.input_tokens, result.output_tokens)

    accepted, rejected = builder.assemble(content, items, kind=kind, job=job)
    result.rejected = rejected
    lines = builder.with_fallbacks(accepted, rejected, items)
    if not lines:
        # No model, or nothing of its answer survived: the profile as written.
        lines = [dict(builder.fact_line(item), section=item.get("category") or "experience")
                 for item in items]

    if kind == builder.RESUME:
        result.blocks = builder.resume_blocks(lines, items, profile, contact)
    elif kind == builder.COVER_LETTER:
        result.blocks = builder.contact_block(profile, contact) + [
            {"text": f"Application for {job.get('title') or 'this role'}"
                     + (f" at {job['company_name']}" if job.get("company_name") else ""),
             "item_id": None, "category": "heading", "origin": "code", "editable": False,
             "section": "heading"},
            *[dict(line, section="body") for line in lines],
        ]
    else:
        result.blocks = []
    answers, answer_rejects = builder.answers_from(content, items)
    result.questions = answers
    result.rejected = result.rejected + answer_rejects
    return result


def save(client, user_id: str, job: dict, kind: str, result: BuildResult, *,
         hr_email: str | None, email_draft: dict | None, source_resume_id: str | None) -> dict:
    row = {
        "user_id": user_id, "document_type": kind, "job_id": job.get("id"),
        "company_name": job.get("company_name"), "job_title": job.get("title"),
        "title": f"{kind.replace('_', ' ').title()} - {job.get('title') or 'job'}",
        "status": "draft", "blocks": result.blocks, "questions": result.questions,
        "missing_skills": result.missing_skills, "rejected_lines": result.rejected,
        "needs_user_input": result.needs_user_input, "advice": result.advice,
        "hr_email": hr_email, "email_draft": email_draft, "source_resume_id": source_resume_id,
        "llm_model": result.model, "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens, "cost_usd": round(result.cost_usd, 6),
    }
    return client.table("generated_documents").insert(row).execute().data[0]


def hr_email_for(client, job: dict) -> tuple[str | None, dict | None]:
    """An official hiring address the company published, and a draft the user
    can copy or open in their own mail app. Nothing is ever sent from here."""
    company_id = job.get("company_id")
    if not company_id:
        return None, None
    rows = client.table("company_contacts").select("value,purpose,contact_type,source_url") \
        .eq("company_id", company_id).eq("contact_type", "email").execute().data or []
    hiring = [r for r in rows if r.get("purpose") == "hiring"]
    if not hiring:
        return None, None
    contact = hiring[0]
    subject = f"Application for {job.get('title') or 'the open role'}"
    body = (f"Dear {job.get('company_name') or 'Hiring team'},\n\n"
            f"I would like to apply for {job.get('title') or 'the open role'}"
            f"{' at ' + job['company_name'] if job.get('company_name') else ''}. "
            "My resume is attached.\n\nThank you for your time.\n")
    return contact["value"], {"to": contact["value"], "subject": subject, "body": body,
                              "source_url": contact.get("source_url"),
                              "note": "Nothing is sent from this app. Copy it, or open it in your own mail app."}
