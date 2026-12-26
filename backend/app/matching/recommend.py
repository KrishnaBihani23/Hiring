"""Which matches may be recommended, and in what order.

Recommending is stricter than searching. A job the user can find by searching
is not automatically a job to put in front of them:

* Only the role families they asked for, with related families kept below the
  exact ones. An unrelated family is never recommended.
* Never a senior role to someone who asked for fresher work.
* A job whose posting does not say what it wants goes to its own
  "Not enough details" list, not into the recommendations.
* A low-confidence job never sits above a similar high-confidence one just
  because the posting left things out: ranking subtracts what a job could not
  show, so missing information can never buy a higher place.
* The list is never padded. If three jobs are good, three are shown.
"""

from __future__ import annotations

CONFIDENCE_RANK = {"high": 2, "medium": 1, "low": 0}

# A related family is shown below an exact one: it has to be this much better
# before it outranks work the user actually asked for.
ROLE_PENALTY = {"exact": 0, "related": 5, "unknown": 5, "unrelated": 100}

# How many points a job must make up for being less well evidenced. A
# low-confidence job has to be more than this much better than a
# high-confidence one before it is shown above it, so missing information can
# never buy a place on its own.
CONFIDENCE_PENALTY = {"high": 0, "medium": 5, "low": 10}


def recommendable(match: dict) -> bool:
    """Whether a match may be put in front of the user at all."""
    if match.get("not_interested"):
        return False
    if match.get("role_fit") == "unrelated":
        return False
    if match.get("senior_for_fresher"):
        return False
    return True


def has_enough_details(match: dict) -> bool:
    """A posting that never said what it wants cannot be recommended on merit."""
    reasons = {r.get("part"): r for r in (match.get("reasons") or [])}
    skills = reasons.get("required_skills") or {}
    return skills.get("score") is not None


def effective_score(match: dict) -> float:
    """The score a job is ranked by: its own, less what it could not show.

    Two jobs of similar strength are ordered by how well each is evidenced, so
    a low-confidence job never sits above a similar high-confidence one just
    because its posting left things out.
    """
    score = match.get("score") or 0
    return (score
            - CONFIDENCE_PENALTY.get(match.get("confidence") or "low", 10)
            - ROLE_PENALTY.get(match.get("role_fit") or "unknown", 5))


def order_key(match: dict) -> tuple:
    """Best evidenced first, with the score itself breaking any tie."""
    return (-effective_score(match), -(match.get("score") or 0))


def split(matches: list[dict], *, limit: int, min_score: int = 0) -> tuple[list[dict], list[dict]]:
    """Returns (recommended, not_enough_details).

    Nothing is padded: a job only appears if it earns its place.
    """
    allowed = [m for m in matches if recommendable(m)]
    thin = [m for m in allowed if not has_enough_details(m)]
    strong = [m for m in allowed if has_enough_details(m) and (m.get("score") or 0) >= min_score]
    strong.sort(key=order_key)
    thin.sort(key=order_key)
    return strong[:limit], thin[:limit]
