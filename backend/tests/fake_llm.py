"""A fake LLM provider for automated tests. It never calls a network.

`ScriptedLLM` returns prepared outputs (or raises prepared errors) and records
what it was asked. `quote_extractor` builds a realistic output by quoting
lines of the resume it was given, like a well-behaved model would.
"""

import re

from app.llm.provider import LLMError, LLMResult
from app.profile_items.categories import CATEGORIES


def empty_output() -> dict:
    return {c.llm_key: [] for c in CATEGORIES.values()}


def item(category: str, source_text: str, **fields) -> dict:
    spec = CATEGORIES[category]
    out = {name: ([] if name in spec.list_fields else "") for name in spec.fields}
    out.update(fields)
    out["source_text"] = source_text
    return out


def output(**lists) -> dict:
    result = empty_output()
    for category, items in lists.items():
        result[CATEGORIES[category].llm_key] = items
    return result


class ScriptedLLM:
    model = "fake-llm"

    def __init__(self, *responses) -> None:
        # Each response: a dict (returned), an LLMError (raised), or a
        # callable taking the user message and returning a dict.
        self.responses = list(responses)
        self.calls: list[dict] = []

    def complete_json(self, *, system, user, schema_name, schema, max_output_tokens):
        self.calls.append({"system": system, "user": user, "schema": schema, "max_output_tokens": max_output_tokens})
        if not self.responses:
            raise AssertionError("ScriptedLLM called more times than expected")
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, LLMError):
            raise response
        content = response(user) if callable(response) else response
        return LLMResult(content=content, input_tokens=len(system + user) // 4, output_tokens=200, model=self.model)


def job_text_from(user_message: str) -> str | None:
    match = re.search(r"<<<JOB_START>>>\n(.*)\n<<<JOB_END>>>", user_message, re.S)
    return match.group(1) if match else None


def requirement_reader(user_message: str) -> dict:
    """Behaves like a careful model reading one job posting: every requirement
    it returns is a skill the posting really names, quoted from the sentence
    it appears in."""
    from app.matching import skills as skill_vocab

    text = job_text_from(user_message) or ""
    found = skill_vocab.find_in_text(text)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?\n])\s+", text) if s.strip()]

    def quote_for(name: str) -> str:
        for sentence in sentences:
            if skill_vocab.find_in_text(sentence).get(name):
                return sentence.strip(" .")
        return ""

    required, preferred = [], []
    for name in found:
        quote = quote_for(name)
        if not quote:
            continue
        entry = {"name": name, "source_text": quote}
        (preferred if re.search(r"\b(?:a plus|nice to have|good to have|preferred)\b", quote, re.I)
         else required).append(entry)

    years = re.search(r"(\d{1,2})\+?\s*(?:-|to)?\s*(\d{1,2})?\s*years?", text, re.I)
    quote = ""
    if years:
        quote = next((s.strip(" .") for s in sentences if years.group(0) in s), "")
    return {
        "required_skills": required[:30],
        "preferred_skills": preferred[:30],
        "min_years": float(years.group(1)) if years and quote else None,
        "max_years": float(years.group(2)) if years and years.group(2) and quote else None,
        "experience_source_text": quote or None,
        "education": [],
    }


def profile_items_from(user_message: str) -> list[dict] | None:
    """The items a document request listed, or None if this is not one."""
    match = re.search(r"<<<PROFILE_START>>>\n(.*?)\n<<<PROFILE_END>>>", user_message, re.S)
    if not match:
        return None
    import json

    try:
        return json.loads(match.group(1))
    except Exception:
        return []


def document_writer(user_message: str) -> dict:
    """Behaves like a careful model tailoring a profile: it only ever repeats
    the words of the item it points at, so nothing is ever invented."""
    items = profile_items_from(user_message) or []
    pick = [i for i in items if i.get("kind") in ("experience", "internship", "project")] or items
    lines = [{"item_id": i["id"], "section": i.get("kind") or "experience",
              "text": str(i.get("text") or "")[:300]} for i in pick[:6]]
    first = lines[0]["item_id"] if lines else ""
    return {
        "summary": lines[:1],
        "lines": lines,
        "cover_letter": lines[:3],
        "answers": ([{"key": "relevant_experience", "item_ids": [first],
                      "answer": str(pick[0].get("text") or "")[:200]}] if lines else []),
    }


def answer_for(user_message: str) -> dict:
    """Routes a request to the right fake reader by the markers it carries."""
    if profile_items_from(user_message) is not None:
        return document_writer(user_message)
    if "<<<TITLES_START>>>" in user_message:
        return {"roles": []}
    if job_text_from(user_message) is not None:
        return requirement_reader(user_message)
    return quote_extractor(user_message)


def resume_text_from(user_message: str) -> str:
    match = re.search(r"<<<RESUME_START>>>\n(.*)\n<<<RESUME_END>>>", user_message, re.S)
    assert match, "resume text was not wrapped in the expected markers"
    return match.group(1)


def quote_extractor(user_message: str) -> dict:
    """Behaves like a careful model on the sample resumes: every value is
    copied from a line of the resume and that line is the source quote."""
    text = resume_text_from(user_message)
    lines = [line.strip() for line in text.split("\n") if line.strip()]

    def line_with(fragment: str) -> str | None:
        return next((line for line in lines if fragment in line), None)

    result = empty_output()
    if (src := line_with("Sample Institute of Technology")):
        grade = re.search(r"CGPA: ([\d.]+/10)", text)
        result["education"].append(item("education", src, institution="Sample Institute of Technology, Pune",
                                         degree="B.Tech", field_of_study="Computer Science and Engineering",
                                         grade=grade.group(1) if grade else ""))
    if (src := line_with("Demo College of Engineering")):
        result["education"].append(item("education", src, institution="Demo College of Engineering",
                                         degree="B.E.", field_of_study="Electronics and Communication",
                                         start_date="2019", end_date="2023", grade="7.9 CGPA", location="Chennai"))
    if (src := line_with("Demo Fintech")):
        result["internships"].append(item("internship", src, organization="Demo Fintech Pvt Ltd",
                                          title="Software Development Intern", location="Bengaluru",
                                          start_date="May 2024", end_date="July 2024"))
    if (src := line_with("Placeholder Systems")):
        result["experience"].append(item("experience", src, organization="Placeholder Systems Ltd",
                                         title="Associate Software Engineer", location="Hyderabad",
                                         start_date="Aug 2023", end_date="Present"))
    if (src := line_with("Campus Canteen App")):
        result["projects"].append(item("project", src, name="Campus Canteen App",
                                       technologies=["React Native", "Firebase"]))
    if (src := line_with("Python, Java, SQL")):
        for skill in ("Python", "Java", "SQL", "React", "Git"):
            result["skills"].append(item("skill", src, name=skill))
    if (src := line_with("AWS Certified")):
        result["certifications"].append(item("certification", src, name="AWS Certified Cloud Practitioner",
                                             issuer="Amazon Web Services", date="2024"))
    if (src := line_with("Winner, Sample Hackathon")):
        result["achievements"].append(item("achievement", src, title="Sample Hackathon 2023", result="Winner", date="2023"))
    return result


# ------------------------------------------------------ the chat assistant
def chat_tool_call(messages: list[dict]) -> dict:
    """Behaves like a careful model choosing a tool for the chat assistant.

    Only for e2e (browser) tests: it reads the last thing the person wrote and
    picks one of the real tools by simple keywords, exactly as a model would be
    expected to, with no network call. Returns an OpenAI-style assistant
    message: either `tool_calls`, or a plain `content` reply.
    """
    import json
    import re as _re

    last_user = next((m.get("content") or "" for m in reversed(messages) if m.get("role") == "user"), "")
    lowered = last_user.casefold()

    uuid_match = _re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", last_user, _re.I)
    if uuid_match and any(w in lowered for w in ("applied", "mark", "track")):
        return {"role": "assistant", "content": "", "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": "update_application",
                        "arguments": json.dumps({"job_id": uuid_match.group(0), "status": "applied"})},
        }]}
    if any(w in lowered for w in ("find", "search", "dikhao", "dhundo", "dhoondo")):
        query = _re.sub(r"\b(find|search|jobs?|dikhao|dhundo|dhoondo|me|please)\b", " ", lowered)
        query = _re.sub(r"\s+", " ", query).strip()[:60]
        args = {"query": query}
        if "pune" in lowered:
            args["city"] = "pune"
        return {"role": "assistant", "content": "", "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": "search_jobs", "arguments": json.dumps(args)},
        }]}
    return {"role": "assistant", "content": "I can help you search jobs, see your matches, or check your applications."}
