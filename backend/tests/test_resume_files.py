"""Bad and good files: real-type detection, size limits, zip bombs, macros,
XML entities, encrypted, corrupt, empty, scanned and very long files.
No external services needed."""

import pytest

from app.resumes.files import MAX_FILE_BYTES, FileRejected, check_upload, clean_display_name
from app.resumes.text_extraction import ExtractionFailed, extract_text, extract_text_in_process
from tests import sample_files as samples


def rejected_code(data: bytes, name: str) -> str:
    with pytest.raises(FileRejected) as info:
        check_upload(data, name)
    return info.value.code


def test_valid_pdf_and_docx_are_accepted():
    name, pdf = samples.sample_resume_file("fresher_pdf")
    assert check_upload(pdf, name).kind == "pdf"
    name, docx = samples.sample_resume_file("experienced_docx")
    checked = check_upload(docx, name)
    assert checked.kind == "docx" and checked.mime.endswith("wordprocessingml.document")


@pytest.mark.parametrize(
    ("data", "name", "code"),
    [
        (b"", "resume.pdf", "empty_file"),
        (b"%PDF-1.4" + b"0" * MAX_FILE_BYTES, "resume.pdf", "file_too_large"),
        (samples.PNG_BYTES, "resume.pdf", "unsupported_type"),  # an image renamed to .pdf
        (b"Just some text pretending to be a PDF", "resume.pdf", "unsupported_type"),
        (samples.pdf_from_lines(["x"]), "resume.exe", "unsupported_type"),
        (samples.pdf_from_lines(["x"]), "resume", "unsupported_type"),
        (samples.pdf_from_lines(["x"]), "resume.docx", "extension_mismatch"),  # real PDF named .docx
        (samples.docx_from_lines(["x"]), "resume.pdf", "extension_mismatch"),  # real DOCX named .pdf
        (samples.OLE_DOC, "resume.docx", "legacy_or_encrypted_office"),  # old .doc / encrypted Office
        (samples.OLE_DOC, "resume.doc", "unsupported_type"),
        (b"PK\x03\x04 not really a zip", "resume.docx", "corrupt_file"),
        (samples.zip_bomb_docx(), "resume.docx", "unsafe_file"),
        (samples.entity_docx(), "resume.docx", "unsafe_file"),
        (samples.macro_docx(), "resume.docx", "macro_file"),
    ],
)
def test_bad_files_are_rejected_before_storage(data, name, code):
    assert rejected_code(data, name) == code


def test_plain_zip_renamed_to_docx_is_rejected():
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("notes.txt", "hello")
    assert rejected_code(buffer.getvalue(), "resume.docx") == "not_a_docx"


def test_display_name_is_cleaned_and_never_a_path():
    assert clean_display_name("..\\..\\etc/passwd\x00.pdf") == "passwd.pdf"
    assert clean_display_name("") == "resume"
    assert len(clean_display_name("a" * 500 + ".pdf")) == 200


def test_text_is_extracted_from_pdf_and_docx_tables():
    _, pdf = samples.sample_resume_file("fresher_pdf")
    text = extract_text_in_process("pdf", pdf).text
    assert "Sample Institute of Technology" in text
    _, docx = samples.sample_resume_file("experienced_docx")
    docx_text = extract_text_in_process("docx", docx).text
    assert "Placeholder Systems Ltd" in docx_text
    assert "Spring Boot, Kafka" in docx_text  # from the table


@pytest.mark.parametrize(
    ("kind", "data", "code"),
    [
        ("pdf", samples.scanned_pdf(), "no_text_found"),
        ("pdf", samples.encrypted_pdf(), "encrypted_file"),
        ("pdf", samples.corrupt_pdf(), "corrupt_file"),
        ("pdf", samples.pdf_from_lines(["Page of a very long document with plenty of text."], pages=25), "too_many_pages"),
        ("docx", samples.docx_from_lines([""]), "no_text_found"),
    ],
)
def test_unreadable_files_fail_with_a_clear_code(kind, data, code):
    with pytest.raises(ExtractionFailed) as info:
        extract_text_in_process(kind, data)
    assert info.value.code == code
    assert info.value.message


def test_pdf_encrypted_with_empty_password_is_still_read():
    from io import BytesIO

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(BytesIO(samples.sample_resume_file("fresher_pdf")[1])).pages:
        writer.add_page(page)
    writer.encrypt(user_password="", owner_password="owner-only")
    buffer = BytesIO()
    writer.write(buffer)
    assert "Ananya Rao" in extract_text_in_process("pdf", buffer.getvalue()).text


def test_extraction_runs_in_a_child_process_with_a_timeout():
    _, pdf = samples.sample_resume_file("fresher_pdf")
    assert "CGPA" in extract_text("pdf", pdf, timeout_seconds=60).text
    with pytest.raises(ExtractionFailed) as info:
        extract_text("pdf", samples.scanned_pdf(), timeout_seconds=60)
    assert info.value.code == "no_text_found"


def test_extraction_timeout_is_enforced(monkeypatch):
    # A file that keeps the parser busy is killed after the timeout.
    _, pdf = samples.sample_resume_file("fresher_pdf")
    with pytest.raises(ExtractionFailed) as info:
        extract_text("pdf", pdf, timeout_seconds=0.001)
    assert info.value.code == "extraction_timeout"
