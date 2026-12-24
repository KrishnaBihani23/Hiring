from pydantic import BaseModel, Field, computed_field

# What the user sees for each stored code. Never includes file content.
STATUS_MESSAGES = {
    "no_text_found": "We couldn't find any text in this file. It may be a scanned image. "
                     "You can add your details manually below.",
    "encrypted_file": "This file is password-protected. Remove the password and upload it again.",
    "corrupt_file": "This file is damaged and can't be read.",
    "too_many_pages": "This file is too long to be a resume (more than 20 pages).",
    "unsafe_file": "This file could not be read safely and was rejected.",
    "extraction_timeout": "Reading this file took too long. It may be damaged or unusually complex.",
    "file_changed": "The stored file doesn't match what was uploaded. Please upload it again.",
    "invalid_record": "This resume record is invalid. Please delete it and upload again.",
    "storage_unavailable": "The file storage could not be reached. Please try again.",
    "daily_limit_reached": "You've reached today's limit for AI resume processing. Try again tomorrow, "
                           "or add your details manually.",
    "ai_timeout": "The AI service took too long. Please try again.",
    "ai_unavailable": "The AI service is unavailable right now. Please try again later.",
    "ai_rate_limited": "The AI service is busy. Please try again later.",
    "ai_invalid_output": "The AI returned a response we couldn't use. Please try again.",
    "ai_output_too_long": "The AI response was cut off. Please try again.",
    "ai_refused": "The AI service declined to process this resume. You can add your details manually.",
    "ai_auth_failed": "The AI service is misconfigured (API key rejected). Please tell the administrator.",
    "ai_request_rejected": "The AI service rejected the request. Please tell the administrator.",
    "too_many_attempts": "Processing failed several times. Please try again.",
    "internal_error": "Something went wrong while processing this resume. Please try again.",
    # notices (not failures)
    "ai_not_configured": "AI processing is not set up, so only contact details were read from this file. "
                         "Add the rest of your details manually.",
    "nothing_found": "No profile items were found in this resume. You can add them manually.",
}

RETRYABLE = {
    "storage_unavailable", "ai_timeout", "ai_unavailable", "ai_rate_limited", "extraction_timeout",
    "ai_invalid_output", "ai_output_too_long", "daily_limit_reached", "too_many_attempts", "internal_error",
    "ai_auth_failed", "ai_request_rejected",
}


class Resume(BaseModel):
    id: str
    user_id: str
    file_name: str
    content_type: str | None = None
    file_kind: str | None = None
    file_size: int | None = None
    status: str
    error_code: str | None = None
    notice: str | None = None
    attempts: int = 0
    stats: dict = Field(default_factory=dict)
    extracted_contact: dict = Field(default_factory=dict)
    ai_consent_at: str | None = None
    processed_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None

    @computed_field
    @property
    def message(self) -> str | None:
        code = self.error_code if self.status == "failed" else self.notice
        return STATUS_MESSAGES.get(code or "")

    @computed_field
    @property
    def can_retry(self) -> bool:
        if self.status == "failed":
            return (self.error_code or "") in RETRYABLE
        return self.status == "completed" and self.notice == "ai_not_configured"
