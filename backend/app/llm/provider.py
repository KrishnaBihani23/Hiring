"""LLM provider interface and an OpenAI-compatible implementation.

Any service exposing POST {LLM_BASE_URL}/chat/completions in the OpenAI
format works (OpenAI, Azure OpenAI-compatible gateways, OpenRouter, Groq,
Together, a local vLLM/Ollama server, ...). Nothing here logs prompts or
responses: they contain resume text.
"""

import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.core.config import Settings, get_settings

logger = logging.getLogger("app.llm")

_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class LLMError(Exception):
    """`code` is stable and safe to store/show; never contains prompt text."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class LLMResult:
    content: dict
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    attempts: int = 1
    meta: dict = field(default_factory=dict)
    # Set only by complete_tools: what the model asked to run, and its words.
    tool_calls: list[dict] = field(default_factory=list)


class LLMProvider(Protocol):
    model: str

    def complete_json(
        self, *, system: str, user: str, schema_name: str, schema: dict, max_output_tokens: int
    ) -> LLMResult:
        """Returns the parsed JSON object the model produced. Raises LLMError."""
        ...

    def complete_tools(
        self, *, system: str, messages: list[dict], tools: list[dict], max_output_tokens: int
    ) -> LLMResult:
        """Returns the model's words and any tool it asked to run."""
        ...


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        response_format: str = "json_schema",
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, max_retries)
        self.response_format = response_format
        self._transport = transport
        self._sleep = sleep

    def _payload(self, system: str, user: str, schema_name: str, schema: dict, max_output_tokens: int) -> dict:
        if self.response_format == "json_object":
            response_format: dict = {"type": "json_object"}
            system = f"{system}\n\nReturn one JSON object that matches this JSON Schema:\n{json.dumps(schema)}"
        else:
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            }
        return {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_output_tokens,
            "response_format": response_format,
        }

    def _backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), 10.0)
            except ValueError:
                pass
        return min(2 ** attempt, 8) + random.uniform(0, 0.25)

    def complete_tools(
        self, *, system: str, messages: list[dict], tools: list[dict], max_output_tokens: int
    ) -> LLMResult:
        """One turn of a tool-calling conversation.

        The same retries, timeouts and error codes as complete_json; only the
        request body and the reading of the answer differ.
        """
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": max_output_tokens,
        }
        return self._send(payload, parse=self._parse_tools)

    def complete_json(
        self, *, system: str, user: str, schema_name: str, schema: dict, max_output_tokens: int
    ) -> LLMResult:
        payload = self._payload(system, user, schema_name, schema, max_output_tokens)
        return self._send(payload, parse=self._parse)

    def _send(self, payload: dict, *, parse) -> LLMResult:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        timeout = httpx.Timeout(self.timeout_seconds, connect=min(10.0, self.timeout_seconds))

        last_error = LLMError("ai_unavailable", "The AI service could not be reached.")
        with httpx.Client(timeout=timeout, transport=self._transport) as client:
            for attempt in range(self.max_retries + 1):
                if attempt:
                    self._sleep(self._backoff(attempt, retry_after))
                retry_after = None
                try:
                    response = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                except httpx.TimeoutException:
                    last_error = LLMError("ai_timeout", "The AI service took too long to respond.")
                    logger.warning("llm_request_timeout", extra={"status_code": None})
                    continue
                except httpx.HTTPError:
                    last_error = LLMError("ai_unavailable", "The AI service could not be reached.")
                    logger.warning("llm_request_failed")
                    continue

                if response.status_code in _RETRYABLE_STATUS:
                    retry_after = response.headers.get("retry-after")
                    code = "ai_rate_limited" if response.status_code == 429 else "ai_unavailable"
                    last_error = LLMError(code, "The AI service is busy. Please try again later.")
                    logger.warning("llm_request_retryable_status", extra={"status_code": response.status_code})
                    continue
                if response.status_code in (401, 403):
                    raise LLMError("ai_auth_failed", "The AI service rejected the API key.")
                if response.status_code >= 400:
                    logger.warning("llm_request_rejected", extra={"status_code": response.status_code})
                    raise LLMError("ai_request_rejected", "The AI service rejected the request.")

                return parse(response, attempt + 1)

        raise last_error

    def _parse_tools(self, response: httpx.Response, attempts: int) -> LLMResult:
        """Reads the model's words and the tool it asked for.

        A malformed answer is not an error here: it comes back with no tool
        calls, and the caller simply replies with the text.
        """
        try:
            body = response.json()
            choice = body["choices"][0]
            message = choice.get("message") or {}
        except (ValueError, KeyError, IndexError):
            raise LLMError("ai_invalid_output", "The AI service sent something unreadable.")
        calls = []
        for call in message.get("tool_calls") or []:
            function = (call or {}).get("function") or {}
            name = function.get("name")
            if isinstance(name, str) and name:
                calls.append({"name": name, "arguments": function.get("arguments") or "{}"})
        usage = body.get("usage") or {}
        return LLMResult(
            content={}, tool_calls=calls, model=body.get("model") or self.model, attempts=attempts,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            meta={"content": message.get("content") or ""})

    def _parse(self, response: httpx.Response, attempts: int) -> LLMResult:
        try:
            body = response.json()
            choice = body["choices"][0]
            content = choice["message"].get("content")
            finish_reason = choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMError("ai_invalid_output", "The AI service returned an unreadable response.") from None

        if finish_reason == "length":
            raise LLMError("ai_output_too_long", "The AI response was cut off by the token limit.")
        if choice["message"].get("refusal"):
            raise LLMError("ai_refused", "The AI service declined to process this resume.")
        if not isinstance(content, str) or not content.strip():
            raise LLMError("ai_invalid_output", "The AI service returned an empty response.")
        try:
            parsed = json.loads(content)
        except ValueError:
            raise LLMError("ai_invalid_output", "The AI service returned invalid JSON.") from None
        if not isinstance(parsed, dict):
            raise LLMError("ai_invalid_output", "The AI service returned JSON of the wrong shape.")

        usage = body.get("usage") or {}
        return LLMResult(
            content=parsed,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            model=str(body.get("model") or self.model),
            attempts=attempts,
        )


def get_llm_provider(settings: Settings | None = None) -> LLMProvider | None:
    """Returns None when no LLM is configured; the app then runs without AI."""
    settings = settings or get_settings()
    if not settings.llm_configured:
        return None
    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        response_format=settings.llm_response_format,
    )
