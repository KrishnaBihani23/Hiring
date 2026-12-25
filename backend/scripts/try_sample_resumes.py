"""Runs the three made-up sample resumes through the real extraction code and
prints what was found. No database or storage is touched.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.try_sample_resumes          # uses the LLM in the root .env
    .venv\\Scripts\\python.exe -m scripts.try_sample_resumes --fake   # uses the test fake, no network
    .venv\\Scripts\\python.exe -m scripts.try_sample_resumes --only injection_pdf

The samples are fictional (example.com addresses, dummy numbers). Without
LLM_API_KEY in the root .env the script falls back to the fake and says so.
Prints token counts and, if LLM_*_COST_PER_MTOK are set, the cost per resume.
"""

import argparse
import json
import time

from app.core.config import get_settings
from app.llm.provider import LLMError, get_llm_provider
from app.resumes.ai_extraction import extract_items
from app.resumes.contacts import find_contacts, redact_contacts
from app.resumes.files import check_upload
from app.resumes.text_extraction import extract_text
from tests import sample_files
from tests.fake_llm import ScriptedLLM, quote_extractor


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fake", action="store_true", help="use the offline fake LLM")
    parser.add_argument("--only", action="append", choices=list(sample_files.SAMPLE_RESUMES),
                        help="run only this sample (repeatable)")
    args = parser.parse_args()

    settings = get_settings()
    provider = None if args.fake else get_llm_provider(settings)
    label = f"real LLM ({settings.llm_model})" if provider else "FAKE LLM (no LLM_API_KEY configured, or --fake)"
    provider = provider or ScriptedLLM(quote_extractor)
    print(f"Provider: {label}\n")

    for name in args.only or sample_files.SAMPLE_RESUMES:
        filename, data = sample_files.sample_resume_file(name)
        checked = check_upload(data, filename)
        text = extract_text(checked.kind, data, settings.resume_extract_timeout_seconds)
        contacts = find_contacts(text.text)
        redacted = redact_contacts(text.text)
        started = time.monotonic()
        try:
            outcome = extract_items(provider, redacted, max_input_chars=settings.llm_max_input_chars,
                                    max_output_tokens=settings.llm_max_output_tokens)
        except LLMError as exc:
            print(f"== {filename}: LLM error {exc.code}\n")
            continue
        seconds = time.monotonic() - started
        llm = outcome.llm
        cost = (llm.input_tokens * settings.llm_input_cost_per_mtok + llm.output_tokens * settings.llm_output_cost_per_mtok) / 1e6
        print(f"== {filename} ({checked.kind}, {len(text.text)} chars, {seconds:.1f}s)")
        print("contacts found by code:", json.dumps(contacts))
        print(f"items kept: {len(outcome.items)}, dropped (quote not in resume): {outcome.items_dropped}, "
              f"fields cleared: {outcome.fields_cleared}, instruction sentences removed: {outcome.instructions_removed}")
        print(f"tokens: input {llm.input_tokens}, output {llm.output_tokens}"
              + (f", cost ${cost:.5f}" if cost else ", cost: set LLM_*_COST_PER_MTOK to compute"))
        for found in outcome.items:
            values = {k: v for k, v in found.data.items() if v}
            print(f"  [{found.category}] {json.dumps(values, ensure_ascii=False)}")
        print()


if __name__ == "__main__":
    main()
