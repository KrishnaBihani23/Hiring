"""Text extraction from PDF (pypdf, BSD) and DOCX (python-docx, MIT).
PyMuPDF is deliberately not used (AGPL).

Parsing untrusted files is done in a separate child process with a hard
timeout (and, on Linux/Docker, a memory cap), so a crafted file that makes a
parser loop or balloon cannot take the API server down with it.
"""

import io
import multiprocessing
import re
import unicodedata
from dataclasses import dataclass

MAX_PAGES = 20
MAX_TEXT_CHARS = 100_000
# Fewer meaningful characters than this means "no usable text" (scanned PDF).
MIN_TEXT_CHARS = 40
_CHILD_MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024


class ExtractionFailed(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True)
class ExtractedText:
    text: str
    page_count: int | None
    truncated: bool


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2028\u2029\ufeff]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf(data: bytes) -> tuple[str, int]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")
            except Exception:
                opened = 0
            if not opened:
                raise ExtractionFailed("encrypted_file", "This PDF is password-protected. Remove the password and upload again.")
        page_count = len(reader.pages)
    except ExtractionFailed:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError, AttributeError, IndexError):
        raise ExtractionFailed("corrupt_file", "This PDF is damaged and can't be read.") from None

    if page_count == 0:
        raise ExtractionFailed("corrupt_file", "This PDF has no pages.")
    if page_count > MAX_PAGES:
        raise ExtractionFailed(
            "too_many_pages", f"This PDF has {page_count} pages. Resumes longer than {MAX_PAGES} pages aren't processed."
        )

    parts: list[str] = []
    total = 0
    for page in reader.pages:
        try:
            page_text = page.extract_text() or ""
        except Exception:
            page_text = ""
        parts.append(page_text)
        total += len(page_text)
        if total > MAX_TEXT_CHARS:
            break
    return "\n".join(parts), page_count


def _extract_docx(data: bytes) -> tuple[str, None]:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception:
        raise ExtractionFailed("corrupt_file", "This Word file is damaged and can't be read.") from None

    parts: list[str] = []
    total = 0

    def add(text: str) -> None:
        nonlocal total
        if text and total <= MAX_TEXT_CHARS:
            parts.append(text)
            total += len(text)

    for paragraph in document.paragraphs:
        add(paragraph.text)
    for table in document.tables:
        for row in table.rows:
            cells: list[str] = []
            for cell in row.cells:
                if cell.text and cell.text not in cells:
                    cells.append(cell.text)
            add(" | ".join(cells))
    for section in document.sections:
        for paragraph in section.header.paragraphs:
            add(paragraph.text)
    return "\n".join(parts), None


def extract_text_in_process(kind: str, data: bytes) -> ExtractedText:
    """Runs in the current process. Use extract_text() from server code."""
    if kind == "pdf":
        raw, page_count = _extract_pdf(data)
    elif kind == "docx":
        raw, page_count = _extract_docx(data)
    else:
        raise ExtractionFailed("unsupported_type", "Only PDF and Word (.docx) files are accepted.")

    text = clean_text(raw)
    truncated = len(text) > MAX_TEXT_CHARS
    text = text[:MAX_TEXT_CHARS]
    if len(re.sub(r"\W", "", text)) < MIN_TEXT_CHARS:
        raise ExtractionFailed(
            "no_text_found",
            "We couldn't find any text in this file. It may be a scanned image. "
            "You can add your details manually below.",
        )
    return ExtractedText(text=text, page_count=page_count, truncated=truncated)


def _child(kind: str, data: bytes, conn) -> None:  # pragma: no cover - runs in a child process
    try:
        import resource  # POSIX only

        resource.setrlimit(resource.RLIMIT_AS, (_CHILD_MEMORY_LIMIT_BYTES, _CHILD_MEMORY_LIMIT_BYTES))
    except (ImportError, ValueError, OSError):
        pass
    try:
        result = extract_text_in_process(kind, data)
        conn.send(("ok", result.text, result.page_count, result.truncated))
    except ExtractionFailed as exc:
        conn.send(("error", exc.code, exc.message, exc.retryable))
    except MemoryError:
        conn.send(("error", "unsafe_file", "This file needs too much memory to read and was rejected.", False))
    except Exception:
        conn.send(("error", "corrupt_file", "This file is damaged and can't be read.", False))
    finally:
        conn.close()


def extract_text(kind: str, data: bytes, timeout_seconds: float = 30.0) -> ExtractedText:
    """Extracts text in a child process. Raises ExtractionFailed."""
    context = multiprocessing.get_context("spawn")
    parent_conn, child_conn = context.Pipe(duplex=False)
    process = context.Process(target=_child, args=(kind, data, child_conn), daemon=True)
    process.start()
    child_conn.close()
    try:
        if not parent_conn.poll(timeout_seconds):
            raise ExtractionFailed("extraction_timeout", "Reading this file took too long. It may be damaged or unusually complex.")
        try:
            message = parent_conn.recv()
        except EOFError:
            raise ExtractionFailed("unsafe_file", "This file could not be read safely and was rejected.") from None
    finally:
        if process.is_alive():
            process.kill()
        process.join(5)
        parent_conn.close()

    if message[0] == "ok":
        _, text, page_count, truncated = message
        return ExtractedText(text=text, page_count=page_count, truncated=truncated)
    _, code, error_message, retryable = message
    raise ExtractionFailed(code, error_message, retryable)
