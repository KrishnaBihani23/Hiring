import json
import logging
import sys
import time
import traceback
from typing import Any


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter. Never include personal data (email,
    name, tokens, file contents) in log fields - only ids, paths and codes."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": round(time.time(), 3),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in _ALLOWED_EXTRA_FIELDS:
            if hasattr(record, name):
                payload[name] = getattr(record, name)
        if record.exc_info:
            payload["exc_info"] = _exception_without_message(record.exc_info)
        return json.dumps(payload, default=str)


# Only these extra fields are ever written. They hold ids, codes and counts.
_ALLOWED_EXTRA_FIELDS = ("request_id", "user_id", "path", "status_code", "resume_id", "code", "count")


def _exception_without_message(exc_info) -> str:
    """Exception type and stack frames only. Exception messages are dropped
    because some carry data, e.g. a Postgres constraint error quotes the
    failing row, which could contain resume text."""
    exc_type, _exc, tb = exc_info
    frames = "".join(traceback.format_tb(tb)) if tb else ""
    name = getattr(exc_type, "__qualname__", str(exc_type))
    module = getattr(exc_type, "__module__", "")
    return f"{frames}{module}.{name}: <message omitted>"


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())

    # uvicorn installs its own handlers, which would print raw exception
    # messages for errors that escape the app. Route them through ours.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server_logger = logging.getLogger(name)
        server_logger.handlers = [handler]
        server_logger.propagate = False

    # Quiet noisy libraries down to warnings by default.
    for noisy in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
