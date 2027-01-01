"""The assistant's tools.

Each tool is a thin wrapper over the same service the pages use - matching,
discovery, documents, applications, preferences. Nothing here has its own idea
of how the app works, so a change made through chat shows on the pages and a
change made on a page shows in chat.

Two rules hold for every tool:

* **The user is the signed-in user.** `user_id` comes from the token and is
  passed in; no tool takes it as an argument, so the model cannot name someone
  else.
* **Reading is free, changing is not.** A tool marked `confirm` is never run
  when the model asks for it. It is written down as a pending action with a
  plain description and runs only when the person presses the button.

What a tool returns is `cards`: rows from the database, shown as cards. The
model's words are never the source of a job, a company, an address, a link, a
score or a count.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from app.applications import service as applications
from app.core.config import Settings
from app.jobs import synonyms
from app.matching import recommend
from app.matching import roles as role_families

logger = logging.getLogger("app.chat")

MAX_CARDS = 8


@dataclass
class ToolResult:
    """What a tool produced. `text` is a plain summary for the model to read;
    `cards` are the rows the page will render."""

    text: str
    cards: list[dict] = field(default_factory=list)
    kind: str = "none"


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    run: Callable[..., ToolResult]
    confirm: bool = False
    # What the user is told before confirming, built from the arguments.
    describe: Callable[[dict], str] | None = None

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.parameters}}


def _object(properties: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": properties,
            "required": required or []}


# ------------------------------------------------------------ reading jobs
# Words that say nothing about which job is wanted.
_STOP_WORDS = {"job", "jobs", "role", "roles", "position", "positions", "opening", "openings",
               "vacancy", "vacancies", "in", "for", "at", "the", "a", "an", "and", "or", "me",
               "show", "find", "please", "any", "some", "work", "hiring"}


def search_jobs(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Open jobs, read through the same filters the Jobs page uses.

    Words are matched together first, so "machine learning" finds machine
    learning roles rather than everything with "learning" in it. Only if that
    finds nothing does it widen to any of the words, so a person asking for
    something the data does not hold still sees the nearest thing.
    """
    columns = ("id,title,company_name,company_id,cities,location,location_confirmed,"
               "experience_level,experience_evidence,employment_type,role_family,apply_url,"
               "job_url,source,posted_at")
    query_text = args.get("query") or ""
    words = [w for w in query_text.replace(",", " ").split()
             if len(w) > 1 and w.casefold() not in _STOP_WORDS][:5]
    # "ml", "ai/ml" and "machine learning" are the same search to a person
    # even though they share no literal word - only used to widen the search
    # once the exact words find nothing, never to narrow the first attempt.
    # Kept as whole phrases, never split into words: a lone "back" or "end"
    # would match far too much by substring (e.g. "back" inside "Backend").
    extra_words = synonyms.expand(query_text)[:5]
    city = (args.get("city") or "").strip().lower().replace(" ", "_")
    level = (args.get("experience") or "").strip().lower()
    family = (args.get("role_family") or "").strip().lower()

    def build(mode: str, terms: list[str] = words):
        query = client.table("jobs").select(columns).eq("status", "open") \
            .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}")
        if city in ("pune", "bengaluru", "remote_india"):
            query = query.contains("cities", [city])
        if level in ("fresher", "internship"):
            query = query.eq("experience_level", level)
        if family in role_families.FAMILIES:
            query = query.eq("role_family", family)
        if terms and mode == "all":
            # One or_ per word: PostgREST ANDs across calls, so every word must
            # appear somewhere on the job.
            for word in terms:
                safe = word.replace("*", "")
                query = query.or_(f"title.ilike.*{safe}*,company_name.ilike.*{safe}*,"
                                  f"department.ilike.*{safe}*")
        elif terms:
            conditions = []
            for word in terms:
                safe = word.replace("*", "")
                conditions += [f"title.ilike.*{safe}*", f"company_name.ilike.*{safe}*",
                               f"department.ilike.*{safe}*"]
            query = query.or_(",".join(conditions))
        return query.order("posted_at", desc=True, nullsfirst=False).limit(MAX_CARDS)

    rows = build("all").execute().data or []
    if not rows and len(words) > 1:
        rows = build("any").execute().data or []
    if not rows and extra_words:
        rows = build("any", words + extra_words).execute().data or []
    if not rows and words and not family:
        # The words may name a kind of work rather than appear in any title:
        # "machine learning" finds nothing by text, but those jobs are in the
        # ai_ml family. Read the words the same way a job title is read.
        guessed = role_families.from_title(" ".join(words))
        if guessed:
            family, words = guessed, []
            rows = build("all").execute().data or []
    if not rows:
        return ToolResult(text="No open job matches that. Nothing was found.", kind="jobs")
    return ToolResult(
        text=f"{len(rows)} open jobs found: " + "; ".join(
            f"{r['title']} at {r.get('company_name') or 'unknown company'}" for r in rows),
        cards=[{"type": "job", **r} for r in rows], kind="jobs")


def show_matches(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """This user's own scored jobs, through the recommendation rules."""
    minimum = int(args.get("min_score") or 0)
    rows = client.table("job_matches").select("*").eq("user_id", user_id) \
        .eq("not_interested", False).gte("score", minimum) \
        .order("score", desc=True, nullsfirst=False).limit(100).execute().data or []
    if not rows:
        return ToolResult(text="There are no scored jobs yet. Nothing was found.", kind="matches")
    strong, thin = recommend.split(rows, limit=MAX_CARDS, min_score=minimum)
    chosen = strong or thin
    jobs = {}
    if chosen:
        jobs = {j["id"]: j for j in client.table("jobs").select(
            "id,title,company_name,cities,location,location_confirmed,experience_level,apply_url,job_url")
            .in_("id", [m["job_id"] for m in chosen]).execute().data or []}
    cards = [{"type": "match", "match": m, "job": jobs.get(m["job_id"])}
             for m in chosen if jobs.get(m["job_id"])]
    if not cards:
        return ToolResult(text="There are no scored jobs to show. Nothing was found.", kind="matches")
    summary = "; ".join(f"{c['job']['title']} scored {c['match']['score']} "
                        f"({c['match']['confidence']} confidence)" for c in cards)
    note = "" if strong else " None of them has enough detail to recommend outright."
    return ToolResult(text=f"{len(cards)} scored jobs: {summary}.{note}", cards=cards, kind="matches")


def explain_score(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Why one job scored what it did, from the saved reasons."""
    job_id = (args.get("job_id") or "").strip()
    rows = []
    if job_id:
        rows = client.table("job_matches").select("*").eq("user_id", user_id) \
            .eq("job_id", job_id).limit(1).execute().data or []
    if not rows and (args.get("job_title") or "").strip():
        title = args["job_title"].strip()
        jobs = client.table("jobs").select("id").ilike("title", f"%{title}%") \
            .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}").limit(5).execute().data or []
        for job in jobs:
            rows = client.table("job_matches").select("*").eq("user_id", user_id) \
                .eq("job_id", job["id"]).limit(1).execute().data or []
            if rows:
                break
    if not rows:
        return ToolResult(text="That job has not been scored for this user. Nothing was found.",
                          kind="explain")
    match = rows[0]
    job = (client.table("jobs").select("id,title,company_name,cities,location,location_confirmed")
           .eq("id", match["job_id"]).limit(1).execute().data or [None])[0]
    parts = "; ".join(f"{r['part']}: {r['detail']}" for r in (match.get("reasons") or []))
    return ToolResult(
        text=(f"Score {match['score']} with {match['confidence']} confidence. {parts}. "
              f"Missing: {', '.join(match.get('missing_information') or []) or 'nothing'}."),
        cards=[{"type": "explain", "match": match, "job": job}], kind="explain")


def find_companies(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Verified companies, with the official contacts published on their own
    sites. Training institutes are left out unless asked for."""
    query = client.table("companies").select(
        "id,name,domain,city,area,industry,size_range,size_verified,size_evidence,"
        "size_source_url,website,careers_url,status,company_type,last_verified_at"
    ).eq("status", "verified")
    area = (args.get("area") or "").strip()
    if area:
        query = query.ilike("area", f"%{area}%")
    industry = (args.get("industry") or "").strip()
    if industry:
        query = query.ilike("industry", f"%{industry}%")
    size = (args.get("size") or "").strip().lower()
    if size in ("small", "medium", "large"):
        from app.discovery.queries import SIZE_GROUPS
        query = query.in_("size_range", SIZE_GROUPS[size]).eq("size_verified", True)
    if not args.get("include_training_institutes"):
        query = query.neq("company_type", "training_institute")
    name = (args.get("name") or "").strip()
    if name:
        query = query.ilike("name", f"%{name}%")

    companies = query.order("last_verified_at", desc=True).limit(40).execute().data or []
    if not companies:
        return ToolResult(text="No verified company matches that. Nothing was found.", kind="companies")

    contacts: dict[str, list[dict]] = {}
    rows = client.table("company_contacts").select("company_id,contact_type,value,purpose,source_url") \
        .in_("company_id", [c["id"] for c in companies]).execute().data or []
    for row in rows:
        contacts.setdefault(row["company_id"], []).append(row)

    wanted_hr = bool(args.get("with_hr_email"))
    cards = []
    for company in companies:
        own = contacts.get(company["id"], [])
        hr = [c for c in own if c["contact_type"] == "email" and c["purpose"] == "hiring"]
        if wanted_hr and not hr:
            continue
        cards.append({"type": "company", **company, "contacts": own})
        if len(cards) >= MAX_CARDS:
            break
    if not cards:
        return ToolResult(
            text=("No verified company matches that with an official hiring address on its own site. "
                  "Nothing was found."), kind="companies")
    return ToolResult(
        text=f"{len(cards)} companies: " + "; ".join(
            f"{c['name']} in {c.get('area') or c.get('city') or 'Pune'}" for c in cards),
        cards=cards, kind="companies")


def linkedin_links(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Parameters for a LinkedIn search.

    The card builds the link with the same helper the Jobs page uses, so there
    is one implementation of what a LinkedIn search link looks like. The model
    never writes a link itself, and the app never opens LinkedIn.
    """
    role = (args.get("role") or "").strip()[:100]
    city = (args.get("city") or "").strip().lower().replace(" ", "_")
    city = city if city in ("pune", "bengaluru", "remote_india") else ""
    experience = (args.get("experience") or "").strip().lower()
    experience = experience if experience in ("fresher", "internship") else ""
    company = (args.get("company") or "").strip()[:100]
    return ToolResult(
        text=(f"A LinkedIn search was prepared for {role or 'any role'}"
              f"{' in ' + city.replace('_', ' ') if city else ''}."),
        cards=[{"type": "links", "role": role, "city": city, "experience": experience,
                "company": company}], kind="links")


def show_applications(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """This user's tracker, read through the same service the page uses."""
    query = client.table("applications").select("*").eq("user_id", user_id).eq("archived", False)
    wanted = [s for s in (args.get("status") or "").split(",") if s in applications.STATUSES]
    if wanted:
        query = query.in_("status", wanted)
    elif args.get("pending_only"):
        query = query.not_.in_("status", list(applications.CLOSED_STATUSES))
    rows = query.order("updated_at", desc=True).limit(MAX_CARDS).execute().data or []
    if not rows:
        return ToolResult(text="There are no applications in the tracker. Nothing was found.",
                          kind="applications")
    counts = applications.counts(
        client.table("applications").select("status").eq("user_id", user_id)
        .eq("archived", False).limit(500).execute().data or [])
    return ToolResult(
        text=(f"{counts['total']} applications, {counts['active']} still going. "
              + "; ".join(f"{r.get('job_title')} at {r.get('company_name') or 'unknown'} "
                          f"({applications.STATUS_LABELS.get(r['status'], r['status'])})" for r in rows)),
        cards=[{"type": "application", **r} for r in rows], kind="applications")


def show_preferences(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    rows = client.table("job_preferences").select("*").eq("user_id", user_id).limit(1).execute().data
    if not rows:
        return ToolResult(text="No job preferences are saved yet. Nothing was found.",
                          kind="preferences")
    row = rows[0]
    return ToolResult(
        text=(f"Roles: {', '.join(row.get('roles') or []) or 'none'}. "
              f"Locations: {', '.join(row.get('locations') or []) or 'none'}. "
              f"Work modes: {', '.join(row.get('work_modes') or []) or 'none'}. "
              f"Job types: {', '.join(row.get('job_types') or []) or 'none'}. "
              f"Experience: {row.get('experience_level') or 'not set'}."),
        cards=[{"type": "preferences", **row}], kind="preferences")


# ------------------------------------------ changing things, and paid work
# Each of these is written down and run only after the user presses the button.
def start_discovery(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Queues a company discovery run - the same queue the Companies page uses."""
    from app.discovery.service import queue_run

    areas = [a for a in (args.get("areas") or []) if isinstance(a, str)][:6]
    industries = [i for i in (args.get("industries") or []) if isinstance(i, str)][:6]
    run = queue_run(client, settings, user_id=user_id, areas=areas, industries=industries,
                    sizes=["small", "medium"])
    return ToolResult(text="A company discovery run was queued. It runs in the background.",
                      cards=[{"type": "discovery_run", **(run or {})}], kind="discovery")


def prepare_document(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Builds a tailored resume or cover letter - the same service the
    Documents page uses, spending the user's own AI budget."""
    from app.documents import service as documents
    from app.llm.provider import get_llm_provider

    kind = (args.get("document_type") or "resume").strip()
    if kind not in ("resume", "cover_letter", "answers"):
        kind = "resume"
    job = documents.job_for(client, user_id, (args.get("job_id") or "").strip())
    if job is None:
        return ToolResult(text="That job could not be found. Nothing was made.", kind="document")
    try:
        result = documents.build(client, settings, user_id, job, kind=kind,
                                 provider=get_llm_provider(settings))
    except documents.NothingToUse:
        return ToolResult(text=("Your profile has nothing confirmed yet, so no document was made. "
                                "Confirm your details on the Profile page first."), kind="document")
    except documents.BudgetSpent:
        return ToolResult(text="Today's AI budget for your account is used up, so nothing was made.",
                          kind="document")
    except documents.AIUnavailable:
        return ToolResult(text="The AI service could not be reached, so nothing was tailored.",
                          kind="document")
    hr_email, draft = documents.hr_email_for(client, job)
    resumes = client.table("resumes").select("id").eq("user_id", user_id) \
        .order("created_at", desc=True).limit(1).execute().data
    saved = documents.save(client, user_id, job, kind, result, hr_email=hr_email,
                           email_draft=draft,
                           source_resume_id=resumes[0]["id"] if resumes else None)
    return ToolResult(
        text=(f"A draft {kind.replace('_', ' ')} was made for {job.get('title')}. "
              f"{len(result.rejected)} AI line(s) were rejected. It needs your approval before "
              "it can be downloaded."),
        cards=[{"type": "document", **saved}], kind="document")


def update_application(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Adds an application or moves it to another status."""
    status = (args.get("status") or "saved").strip()
    if status not in applications.STATUSES:
        return ToolResult(text=f"'{status}' is not one of the statuses, so nothing was changed.",
                          kind="applications")
    job_id = (args.get("job_id") or "").strip()
    existing = None
    if job_id:
        rows = client.table("applications").select("*").eq("user_id", user_id) \
            .eq("job_id", job_id).limit(1).execute().data or []
        existing = rows[0] if rows else None
    if not existing and (args.get("application_id") or "").strip():
        rows = client.table("applications").select("*").eq("user_id", user_id) \
            .eq("id", args["application_id"].strip()).limit(1).execute().data or []
        existing = rows[0] if rows else None

    if existing:
        update = {"status": status}
        if status == applications.APPLIED and not existing.get("applied_on"):
            update["applied_on"] = applications.today_ist().isoformat()
        row = client.table("applications").update(update).eq("id", existing["id"]) \
            .eq("user_id", user_id).execute().data[0]
        return ToolResult(text=f"Moved to {applications.STATUS_LABELS[status]}.",
                          cards=[{"type": "application", **row}], kind="applications")

    job = None
    if job_id:
        job = (client.table("jobs").select(
            "id,title,company_id,company_name,location,cities,location_confirmed,is_remote,"
            "employment_type,experience_level,department,salary,job_url,apply_url,posted_at,"
            "source,role_family,description").eq("id", job_id)
            .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}").limit(1).execute().data
            or [None])[0]
    if job is None:
        return ToolResult(text="That job could not be found, so nothing was added.",
                          kind="applications")
    row = {**applications.row_for_job(user_id, job, status=status), "notes": None}
    if status == applications.APPLIED:
        row["applied_on"] = applications.today_ist().isoformat()
    created = client.table("applications").insert(row).execute().data[0]
    return ToolResult(text=f"Added to your tracker as {applications.STATUS_LABELS[status]}.",
                      cards=[{"type": "application", **created}], kind="applications")


def update_preferences(client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Changes the job preferences matching reads."""
    allowed = {"roles", "locations", "work_modes", "job_types", "experience_level"}
    update = {}
    for key in allowed:
        if key not in args or args[key] is None:
            continue
        value = args[key]
        if key == "experience_level":
            if value in ("fresher", "0-1", "1-3", "3-5", "5+"):
                update[key] = value
        elif isinstance(value, list):
            update[key] = [str(v)[:100] for v in value][:20]
    if not update:
        return ToolResult(text="Nothing was given to change, so nothing was changed.",
                          kind="preferences")
    client.table("job_preferences").upsert({"user_id": user_id, **update},
                                           on_conflict="user_id").execute()
    row = client.table("job_preferences").select("*").eq("user_id", user_id).limit(1).execute().data[0]
    return ToolResult(text="Your job preferences were updated. Scores will be recomputed.",
                      cards=[{"type": "preferences", **row}], kind="preferences")


# ------------------------------------------------------------- the registry
TOOLS: dict[str, Tool] = {}


def _register(tool: Tool) -> None:
    TOOLS[tool.name] = tool


_register(Tool(
    name="search_jobs",
    description="Search the open jobs the user can see. Use for any request to find or list jobs.",
    parameters=_object({
        "query": {"type": "string", "description": "words from the role or company"},
        "city": {"type": "string", "description": "pune, bengaluru or remote_india"},
        "experience": {"type": "string", "description": "fresher or internship"},
        "role_family": {"type": "string", "description": "ai_ml, data, backend, frontend and so on"},
    }), run=search_jobs))

_register(Tool(
    name="show_matches",
    description="Show the user's own scored jobs, best match first.",
    parameters=_object({"min_score": {"type": "integer", "description": "lowest score to show"}}),
    run=show_matches))

_register(Tool(
    name="explain_score",
    description=("Explain why ONE job is or is not a good match for this user: its score, what "
                 "matched and what did not. Use this whenever the user asks why a job suits them, "
                 "or asks about the match for a named job."),
    parameters=_object({"job_id": {"type": "string"}, "job_title": {"type": "string"}}),
    run=explain_score))

_register(Tool(
    name="find_companies",
    description=("Find verified companies and the official contacts published on their own sites. "
                 "Set with_hr_email when the user asks for companies with an HR or hiring address."),
    parameters=_object({
        "name": {"type": "string"},
        "area": {"type": "string", "description": "a Pune area such as Baner or Hinjewadi"},
        "industry": {"type": "string"},
        "size": {"type": "string", "description": "small, medium or large"},
        "with_hr_email": {"type": "boolean"},
        "include_training_institutes": {"type": "boolean"},
    }), run=find_companies))

_register(Tool(
    name="linkedin_links",
    description="Prepare LinkedIn search links for a role, a city or a company.",
    parameters=_object({
        "role": {"type": "string"}, "city": {"type": "string"},
        "experience": {"type": "string"}, "company": {"type": "string"},
    }), run=linkedin_links))

_register(Tool(
    name="show_applications",
    description="Show the user's tracked applications. Set pending_only for the ones still going.",
    parameters=_object({
        "status": {"type": "string", "description": "one or more statuses, comma separated"},
        "pending_only": {"type": "boolean"},
    }), run=show_applications))

_register(Tool(
    name="show_preferences",
    description="Show the user's saved job preferences.",
    parameters=_object({}), run=show_preferences))

_register(Tool(
    name="start_discovery",
    description="Queue a background run that looks for more Pune companies.",
    parameters=_object({
        "areas": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "industries": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
    }),
    run=start_discovery, confirm=True,
    describe=lambda a: ("Start a background search for more Pune companies"
                        + (f" in {', '.join(a.get('areas') or [])}" if a.get("areas") else "")
                        + ". This uses the shared daily search and AI limits.")))

_register(Tool(
    name="prepare_document",
    description=("Build a tailored resume, cover letter or application answers for one job. "
                 "This spends the user's daily AI budget."),
    parameters=_object({
        "job_id": {"type": "string"},
        "document_type": {"type": "string", "description": "resume, cover_letter or answers"},
    }, ["job_id"]),
    run=prepare_document, confirm=True,
    describe=lambda a: (f"Build a {str(a.get('document_type') or 'resume').replace('_', ' ')} "
                        "for this job from your confirmed profile. This uses your daily AI budget.")))

_register(Tool(
    name="update_application",
    description="Add a job to the tracker, or move an application to another status.",
    parameters=_object({
        "job_id": {"type": "string"},
        "application_id": {"type": "string"},
        "status": {"type": "string", "description": "saved, preparing, ready_to_apply, applied, "
                                                    "assessment, interview, offer, selected, "
                                                    "rejected or withdrawn"},
    }, ["status"]),
    run=update_application, confirm=True,
    describe=lambda a: f"Set this application to '{a.get('status')}' in your tracker."))

_register(Tool(
    name="update_preferences",
    description="Change the user's saved job preferences.",
    parameters=_object({
        "roles": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "locations": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "work_modes": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "job_types": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "experience_level": {"type": "string"},
    }),
    run=update_preferences, confirm=True,
    describe=lambda a: ("Change your job preferences to: "
                        + "; ".join(f"{k} = {v}" for k, v in a.items() if v) + ".")))


def schemas() -> list[dict]:
    return [tool.schema() for tool in TOOLS.values()]


def needs_confirmation(name: str) -> bool:
    tool = TOOLS.get(name)
    return bool(tool and tool.confirm)


def describe(name: str, args: dict) -> str:
    tool = TOOLS.get(name)
    if tool is None:
        return f"Run {name}."
    if tool.describe is None:
        return f"Run {name}."
    try:
        return tool.describe(args)
    except Exception:
        return f"Run {name}."


def run_tool(name: str, client, settings: Settings, user_id: str, args: dict) -> ToolResult:
    """Runs one tool. An unknown name, or arguments that make no sense, come
    back as a plain message rather than an error."""
    tool = TOOLS.get(name)
    if tool is None:
        return ToolResult(text=f"There is no tool called {name}.", kind="none")
    if not isinstance(args, dict):
        args = {}
    try:
        return tool.run(client, settings, user_id, args)
    except Exception:
        logger.exception("chat_tool_failed", extra={"tool": name})
        return ToolResult(text=f"The {name} step could not be completed.", kind="none")
