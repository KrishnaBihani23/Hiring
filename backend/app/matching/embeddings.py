"""Local, open-source embeddings for jobs and profiles.

The model runs on this machine: no text leaves the server to be embedded, and
no AI budget is spent. BAAI/bge-small-en-v1.5 is MIT licensed, so commercial
use is allowed; it is served through fastembed (Apache-2.0) as ONNX, which
needs no PyTorch.

Vectors come out L2-normalised, so cosine similarity is a plain dot product.
Every vector is stored with the model that produced it and a hash of the exact
text embedded, so a job or profile is re-embedded only when its text really
changed, and vectors from different models are never compared.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass

logger = logging.getLogger("app.matching")

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_LICENCE = "mit"
MODEL_DIMENSIONS = 384
# The ONNX build fastembed downloads for this model, which is what actually
# produces the numbers; recorded so a change of build can be told apart from a
# change of text.
MODEL_SOURCE = "Qdrant/bge-small-en-v1.5-onnx-Q"

MAX_CHARS = 4000

_lock = threading.Lock()
_model = None


class EmbeddingUnavailable(RuntimeError):
    """The model could not be loaded (not installed, or not downloaded yet)."""


@dataclass(frozen=True)
class ModelInfo:
    name: str
    version: str
    dimensions: int
    licence: str

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"


def model_info() -> ModelInfo:
    """Name and version saved beside every vector. The version pins both the
    ONNX build and the library that runs it."""
    try:
        from fastembed import __version__ as fastembed_version
    except Exception as exc:  # pragma: no cover - import guard
        raise EmbeddingUnavailable(str(exc)) from exc
    return ModelInfo(name=MODEL_NAME, version=f"{MODEL_SOURCE}+fastembed-{fastembed_version}",
                     dimensions=MODEL_DIMENSIONS, licence=MODEL_LICENCE)


def _get_model():
    global _model
    with _lock:
        if _model is None:
            try:
                from fastembed import TextEmbedding
            except Exception as exc:
                raise EmbeddingUnavailable(f"fastembed is not installed: {exc}") from exc
            try:
                _model = TextEmbedding(MODEL_NAME)
            except Exception as exc:
                raise EmbeddingUnavailable(f"could not load {MODEL_NAME}: {exc}") from exc
            logger.info("embedding_model_loaded", extra={"model": MODEL_NAME})
        return _model


def content_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def embed(texts: list[str]) -> list[list[float]]:
    """Embeds a batch. Raises EmbeddingUnavailable if the model cannot run."""
    if not texts:
        return []
    model = _get_model()
    cut = [t.strip()[:MAX_CHARS] or " " for t in texts]
    return [list(map(float, v)) for v in model.embed(cut)]


def similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity. The model returns unit vectors, so this is the dot
    product; it is still divided by the norms in case a stored vector came
    from elsewhere."""
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


# ------------------------------------------------------------ what we embed
def job_text(job: dict) -> str:
    """The parts of a posting that say what the work is.

    Company name and location are left out on purpose: the vector is about the
    work, and location is scored separately from the user's own preferences.
    """
    parts = [job.get("title") or "", job.get("department") or "", job.get("description") or ""]
    return "\n".join(p.strip() for p in parts if p and p.strip())


def profile_text(items: list[dict]) -> str:
    """The parts of a profile that say what the person can do.

    Only the work itself goes in. Name, gender, age, photo, religion, caste,
    marital status and the institution attended are deliberately excluded:
    none of them may influence a score, so none of them is embedded. A degree
    and field of study are kept, because a posting may genuinely require them.
    """
    skills: list[str] = []
    lines: list[str] = []
    for item in items:
        data = item.get("data") or {}
        category = item.get("category")
        if category == "skill":
            name = str(data.get("name") or "").strip()
            if name:
                skills.append(name)
        elif category in ("experience", "internship"):
            title = str(data.get("title") or "").strip()
            description = str(data.get("description") or "").strip()
            if title or description:
                lines.append(" ".join(x for x in (title, description) if x))
        elif category == "project":
            name = str(data.get("name") or "").strip()
            technologies = ", ".join(str(t) for t in (data.get("technologies") or []))
            description = str(data.get("description") or "").strip()
            if name or technologies:
                lines.append(" ".join(x for x in (name, technologies, description) if x))
        elif category == "education":
            degree = str(data.get("degree") or "").strip()
            field = str(data.get("field_of_study") or "").strip()
            if degree or field:
                lines.append(" ".join(x for x in (degree, field) if x))
        elif category == "certification":
            name = str(data.get("name") or "").strip()
            if name:
                lines.append(name)
    if skills:
        lines.insert(0, "Skills: " + ", ".join(skills))
    return "\n".join(lines)
