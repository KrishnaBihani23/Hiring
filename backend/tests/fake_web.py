"""A fake internet for tests: serves saved fixture files from
tests/fixtures/web/<host>/ through an httpx MockTransport, with a fake DNS
resolver. No real network is ever used.

    /             -> index.html
    /robots.txt   -> robots.txt (404 if the file is missing)
    /some-page    -> some-page.html
    www.<host>    -> 301 to https://<host>/
"""

import json
from collections.abc import Callable
from pathlib import Path

import httpx

from app.core.config import Settings
from app.web.fetcher import Fetcher, build_client

FIXTURES = Path(__file__).parent / "fixtures" / "web"
PUBLIC_IP = "93.184.215.14"


class FakeWeb:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []  # (method, url)
        self.routes: dict[str, Callable[[httpx.Request], httpx.Response] | httpx.Response] = {}
        self.dns: dict[str, list[str]] = {}
        self.sleeps: list[float] = []
        self._now = 0.0

    # --------------------------------------------------------- configuration
    def route(self, url: str, response) -> None:
        self.routes[url] = response

    def json(self, url: str, data, status: int = 200) -> None:
        self.routes[url] = httpx.Response(status, json=data)

    def resolve_to(self, host: str, *addresses: str) -> None:
        self.dns[host] = list(addresses)

    # ------------------------------------------------------------- behaviour
    def resolver(self, host: str, port: int) -> list[str]:
        host = host.lower()
        if host in self.dns:
            return self.dns[host]
        return [PUBLIC_IP]

    def _handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append((request.method, url))
        route = self.routes.get(url)
        if route is not None:
            return route(request) if callable(route) else route
        host = request.url.host
        if host.startswith("www.") and (FIXTURES / host[4:]).is_dir():
            return httpx.Response(301, headers={"location": f"https://{host[4:]}{request.url.path}"})
        site = FIXTURES / host
        if not site.is_dir():
            return httpx.Response(404, text="not found", headers={"content-type": "text/html"})
        path = request.url.path
        if path == "/robots.txt":
            file = site / "robots.txt"
            if not file.exists():
                return httpx.Response(404, text="no robots", headers={"content-type": "text/plain"})
            return httpx.Response(200, text=file.read_text(encoding="utf-8"), headers={"content-type": "text/plain"})
        name = "index.html" if path in ("", "/") else path.strip("/").replace("/", "_") + ".html"
        file = site / name
        if not file.exists():
            return httpx.Response(404, text="<html>not found</html>", headers={"content-type": "text/html"})
        return httpx.Response(200, text=file.read_text(encoding="utf-8"),
                              headers={"content-type": "text/html; charset=utf-8"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handler)

    def clock(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self._now += seconds

    def fetcher(self, settings: Settings) -> Fetcher:
        client = build_client(settings, self.resolver, transport=self.transport())
        return Fetcher(settings, client=client, resolver=self.resolver, sleep=self.sleep, clock=self.clock)

    def urls(self) -> list[str]:
        return [url for _, url in self.requests]


def fixture_json(name: str):
    return json.loads((FIXTURES.parent / "ats" / name).read_text(encoding="utf-8"))
