"""Upload checks for resume files. Runs before anything is stored.

The real file type is decided from the bytes, never from the extension or the
browser-supplied content type, and the extension must agree with it. DOCX
files are zip archives, so their structure is inspected (without unpacking
everything) to stop zip bombs, macros and XML entity tricks.
"""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass

MAX_FILE_BYTES = 5 * 1024 * 1024

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MIME_BY_KIND = {"pdf": PDF_MIME, "docx": DOCX_MIME}

# DOCX archive limits. A real resume .docx is a few hundred KB unpacked.
DOCX_MAX_ENTRIES = 300
DOCX_MAX_TOTAL_UNCOMPRESSED = 40 * 1024 * 1024
DOCX_MAX_ENTRY_UNCOMPRESSED = 20 * 1024 * 1024
DOCX_MAX_COMPRESSION_RATIO = 100
DOCX_MAIN_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old .doc, or an encrypted Office file
_ZIP_MAGIC = b"PK\x03\x04"


class FileRejected(Exception):
    """A file that will not be stored. `code` is stable; `message` is safe to
    show to the user and never contains file content."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CheckedFile:
    kind: str  # "pdf" | "docx"
    mime: str
    size: int


def _extension(filename: str) -> str:
    name = filename.strip().lower()
    return name.rsplit(".", 1)[-1] if "." in name else ""


def clean_display_name(filename: str | None) -> str:
    """The original name, for display only. Never used in a storage path."""
    name = unicodedata.normalize("NFKC", filename or "resume")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return (name or "resume")[:200]


def _check_docx(data: bytes) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        raise FileRejected("corrupt_file", "This Word file is damaged and can't be opened.") from None

    with archive:
        entries = archive.infolist()
        if len(entries) > DOCX_MAX_ENTRIES:
            raise FileRejected("unsafe_file", "This Word file has an unusual structure and was rejected.")

        total = 0
        names = set()
        for entry in entries:
            names.add(entry.filename)
            if entry.flag_bits & 0x1:
                raise FileRejected("encrypted_file", "Password-protected files can't be read. Remove the password and upload again.")
            if entry.file_size > DOCX_MAX_ENTRY_UNCOMPRESSED:
                raise FileRejected("unsafe_file", "This Word file expands to an unsafe size and was rejected.")
            if entry.file_size > 1024 * 1024 and entry.file_size > DOCX_MAX_COMPRESSION_RATIO * max(entry.compress_size, 1):
                raise FileRejected("unsafe_file", "This Word file expands to an unsafe size and was rejected.")
            total += entry.file_size
            if total > DOCX_MAX_TOTAL_UNCOMPRESSED:
                raise FileRejected("unsafe_file", "This Word file expands to an unsafe size and was rejected.")

        if "[Content_Types].xml" not in names or "word/document.xml" not in names:
            raise FileRejected("not_a_docx", "This file isn't a Word .docx document.")
        if any(name.lower().endswith("vbaproject.bin") for name in names):
            raise FileRejected("macro_file", "Files with macros aren't accepted. Save it as a normal .docx or PDF.")

        try:
            content_types = archive.read("[Content_Types].xml")
            document_xml = archive.read("word/document.xml")
        except (zipfile.BadZipFile, KeyError, OSError, EOFError, RuntimeError):
            raise FileRejected("corrupt_file", "This Word file is damaged and can't be opened.") from None

        if DOCX_MAIN_CONTENT_TYPE.encode() not in content_types:
            raise FileRejected("not_a_docx", "This file isn't a standard Word .docx document (it may be a macro or template file).")
        for part in (content_types, document_xml):
            head = part[:4096].upper()
            if b"<!DOCTYPE" in head or b"<!ENTITY" in part.upper():
                raise FileRejected("unsafe_file", "This Word file contains unsupported XML features and was rejected.")


def check_upload(data: bytes, filename: str | None) -> CheckedFile:
    """Validates size and real type. Raises FileRejected."""
    if not data:
        raise FileRejected("empty_file", "The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise FileRejected("file_too_large", "The file is larger than 5 MB.")

    extension = _extension(filename or "")
    if extension not in ("pdf", "docx"):
        raise FileRejected("unsupported_type", "Only PDF and Word (.docx) files are accepted.")

    if data.startswith(_OLE_MAGIC):
        raise FileRejected(
            "legacy_or_encrypted_office",
            "This looks like an old .doc file or a password-protected Word file. "
            "Save it as an unprotected .docx or PDF and upload again.",
        )

    if b"%PDF-" in data[:1024]:
        kind = "pdf"
    elif data.startswith(_ZIP_MAGIC):
        kind = "docx"
    else:
        raise FileRejected("unsupported_type", "This file isn't a real PDF or Word (.docx) document.")

    if kind != extension:
        raise FileRejected(
            "extension_mismatch",
            f"The file name ends in .{extension} but the file is actually a {kind.upper()}. Rename it and try again.",
        )

    if kind == "docx":
        _check_docx(data)

    return CheckedFile(kind=kind, mime=MIME_BY_KIND[kind], size=len(data))
