from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.core.middleware import RateLimitMiddleware


def _app(limit: int = 3) -> FastAPI:
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, limit=limit, window_seconds=60.0)

    @app.get("/thing")
    def thing():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


def test_requests_past_the_limit_are_refused_with_429():
    client = TestClient(_app(limit=3))
    for _ in range(3):
        assert client.get("/thing").status_code == 200
    refused = client.get("/thing")
    assert refused.status_code == 429


def test_different_clients_are_counted_apart():
    """TestClient gives every request the same fake client.host, so a real
    two-IP check has to build the ASGI scope directly instead."""
    import asyncio

    async def app(scope, receive, send):
        await PlainTextResponse("ok")(scope, receive, send)

    limiter = RateLimitMiddleware(app, limit=1, window_seconds=60.0)

    def request_from(ip: str) -> Request:
        scope = {"type": "http", "method": "GET", "path": "/thing", "headers": [],
                 "client": (ip, 12345)}
        return Request(scope)

    async def call_next(_request):
        return PlainTextResponse("ok")

    async def run():
        first = await limiter.dispatch(request_from("1.1.1.1"), call_next)
        assert first.status_code == 200
        second = await limiter.dispatch(request_from("1.1.1.1"), call_next)
        assert second.status_code == 429, "the same IP hits its own limit"
        other = await limiter.dispatch(request_from("2.2.2.2"), call_next)
        assert other.status_code == 200, "a different IP has its own, separate bucket"

    asyncio.run(run())


def test_health_is_never_rate_limited():
    client = TestClient(_app(limit=1))
    client.get("/thing")
    for _ in range(5):
        assert client.get("/health").status_code == 200
