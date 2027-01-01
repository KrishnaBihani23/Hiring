import logging
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logger = logging.getLogger("app.request")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request id, logs method/path/status/duration. Never logs
    headers, query params, or body - those can contain tokens or personal data."""

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        start = time.perf_counter()

        response = await call_next(request)

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            f"request_completed duration_ms={duration_ms}",
            extra={
                "path": request.url.path,
                "status_code": response.status_code,
                "request_id": request_id,
            },
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """A simple sliding-window limit per client IP, so one script or one
    bad actor cannot hammer the server or run up its AI bill.

    In-memory, so it only limits a single process - correct for this app's
    one-backend-plus-one-worker deployment; a multi-instance deployment would
    need a shared store (e.g. Redis) instead. `/health` is exempt, since a
    container healthcheck polls it constantly.
    """

    def __init__(self, app, *, limit: int = 120, window_seconds: float = 60.0) -> None:
        super().__init__(app)
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path == "/health":
            return await call_next(request)
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        hits = self._hits.setdefault(client_ip, deque())
        while hits and now - hits[0] > self.window_seconds:
            hits.popleft()
        if len(hits) >= self.limit:
            return JSONResponse(status_code=429,
                                content={"error": {"message": "Too many requests. Please slow down."}})
        hits.append(now)
        # A long-idle client's deque would otherwise sit in memory forever.
        if len(self._hits) > 10000:
            self._hits = {ip: h for ip, h in self._hits.items() if h and now - h[-1] < self.window_seconds}
        return await call_next(request)
