"""Polite, safe HTTP GETs for reading public web pages and public job APIs.

- Every hop (first request and each redirect) passes `guard.check_url`, and
  connections go through `GuardedBackend`, which re-checks the address at
  connect time. Environment proxies are ignored.
- robots.txt is followed for web pages (RFC 9309: a missing robots.txt
  allows everything; a server error or no answer disallows everything;
  401/403 are treated as "disallow").
- One request per host at a time, at least CRAWLER_MIN_DELAY_SECONDS apart
  (or the site's Crawl-delay, up to 10 s; longer delays skip the site).
- Connect/read timeouts plus a total deadline per request; responses are
  cut at CRAWLER_MAX_BYTES.
- Only GET. Pages that ask for a login or show a CAPTCHA are never worked
  around: they fail with `captcha_or_login`.
"""

import re
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib import robotparser
from urllib.parse import urlsplit

import certifi
import httpcore
import httpx

from app.core.config import Settings
from app.web.guard import BlockedURL, GuardedBackend, Resolver, check_url, system_resolver
from app.web.urls import normalize_url, registrable_domain

ROBOTS_TOKEN = "HiringCopilotBot"
MAX_CRAWL_DELAY = 10.0

_HTML_TYPES = ("text/html", "application/xhtml+xml")
_JSON_TYPES = ("application/json", "text/json", "application/ld+json")
_CAPTCHA_RE = re.compile(
    r"g-recaptcha|h-captcha|hcaptcha\.com|cf-challenge|challenge-platform|cf_chl_|"
    r"<title>\s*(?:just a moment|attention required|access denied|verify you are human)|"
    r"captcha-delivery|perimeterx|px-captcha|are you a robot",
    re.IGNORECASE,
)
_PASSWORD_INPUT_RE = re.compile(r"<input[^>]+type\s*=\s*[\"']?password", re.IGNORECASE)


class FetchError(Exception):
    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass
class FetchResult:
    url: str  # final URL after redirects
    status: int
    content_type: str
    text: str
    truncated: bool = False


class GuardedTransport(httpx.HTTPTransport):
    """httpx transport whose connections go through GuardedBackend."""

    def __init__(self, resolver: Resolver = system_resolver) -> None:
        super().__init__(trust_env=False)
        # httpx builds its own pool; replace it with one using our backend.
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(cafile=certifi.where()),
            max_connections=20,
            max_keepalive_connections=10,
            keepalive_expiry=5.0,
            http1=True,
            http2=False,
            network_backend=GuardedBackend(resolver),
        )


def build_client(settings: Settings, resolver: Resolver = system_resolver,
                 transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        transport=transport or GuardedTransport(resolver),
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(settings.crawler_read_timeout_seconds, connect=settings.crawler_connect_timeout_seconds),
        headers={"User-Agent": settings.crawler_user_agent, "Accept-Language": "en-IN,en;q=0.8"},
    )


class Fetcher:
    def __init__(self, settings: Settings, *, client: httpx.Client | None = None, resolver: Resolver | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.resolver = resolver or system_resolver
        self.client = client or build_client(settings, self.resolver)
        self.sleep = sleep
        self.clock = clock
        self._robots: dict[str, robotparser.RobotFileParser | None] = {}
        self._delays: dict[str, float] = {}
        self._last_request: dict[str, float] = {}
        self._lock = threading.Lock()
        self.requests_made = 0

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------- robots
    def _origin(self, url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc.lower()}"

    def _load_robots(self, origin: str) -> robotparser.RobotFileParser | None:
        """None means 'disallow everything'."""
        parser = robotparser.RobotFileParser()
        try:
            result = self._get(origin + "/robots.txt", kind="robots", check_robots=False, max_bytes=500_000)
        except FetchError as exc:
            if exc.status in (404, 410) or (exc.status is not None and 400 <= exc.status < 500 and exc.status not in (401, 403, 429)):
                parser.parse([])  # no robots.txt: everything allowed
                return parser
            return None  # 401/403/429/5xx/unreachable: assume disallowed
        parser.parse(result.text.splitlines())
        return parser

    def robots_allows(self, url: str) -> bool:
        origin = self._origin(url)
        if origin not in self._robots:
            parser = self._load_robots(origin)
            self._robots[origin] = parser
            if parser is not None:
                delay = parser.crawl_delay(ROBOTS_TOKEN) or parser.crawl_delay("*")
                if delay:
                    self._delays[urlsplit(url).hostname or ""] = float(delay)
        parser = self._robots[origin]
        if parser is None:
            return False
        return parser.can_fetch(ROBOTS_TOKEN, url)

    # ------------------------------------------------------------ requests
    def _wait_turn(self, host: str) -> None:
        delay = max(self.settings.crawler_min_delay_seconds, self._delays.get(host, 0.0))
        if delay > MAX_CRAWL_DELAY:
            raise FetchError("crawl_delay_too_long")
        with self._lock:
            last = self._last_request.get(host)
            now = self.clock()
            wait = 0.0 if last is None else last + delay - now
            self._last_request[host] = now + max(wait, 0.0)
        if wait > 0:
            self.sleep(wait)

    def get(self, url: str, *, kind: str = "html", check_robots: bool = True, stay_on_site: str | None = None,
            max_bytes: int | None = None) -> FetchResult:
        """kind: 'html' (web pages), 'json' (public job APIs), 'robots'.
        stay_on_site: a registrable domain that redirects must not leave."""
        return self._get(url, kind=kind, check_robots=check_robots, stay_on_site=stay_on_site, max_bytes=max_bytes)

    def _get(self, url: str, *, kind: str, check_robots: bool, stay_on_site: str | None = None,
             max_bytes: int | None = None) -> FetchResult:
        max_bytes = max_bytes or self.settings.crawler_max_bytes
        current = normalize_url(url)
        if not current:
            raise FetchError("bad_url")
        for _hop in range(self.settings.crawler_max_redirects + 1):
            try:
                check_url(current, self.resolver)
            except BlockedURL as exc:
                raise FetchError("blocked_address" if exc.reason in ("private_address", "private_host") else exc.reason) from exc
            if stay_on_site and registrable_domain(urlsplit(current).hostname or "") != stay_on_site:
                raise FetchError("redirect_off_site")
            if check_robots and not self.robots_allows(current):
                raise FetchError("robots_disallowed")
            self._wait_turn(urlsplit(current).hostname or "")
            response, body, truncated = self._send(current, kind, max_bytes)
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                nxt = normalize_url(location, base=current) if location else None
                if not nxt:
                    raise FetchError("bad_redirect", response.status_code)
                current = nxt
                continue
            return self._finish(current, response, body, truncated, kind)
        raise FetchError("too_many_redirects")

    def _send(self, url: str, kind: str, max_bytes: int) -> tuple[httpx.Response, bytes, bool]:
        accept = {"html": "text/html,application/xhtml+xml;q=0.9", "json": "application/json",
                  "robots": "text/plain"}.get(kind, "*/*")
        deadline = self.clock() + self.settings.crawler_total_timeout_seconds
        self.requests_made += 1
        try:
            with self.client.stream("GET", url, headers={"Accept": accept}) as response:
                chunks: list[bytes] = []
                size = 0
                truncated = False
                if response.status_code < 300 or response.status_code >= 400:
                    for chunk in response.iter_bytes():
                        if self.clock() > deadline:
                            raise FetchError("timeout")
                        size += len(chunk)
                        if size > max_bytes:
                            chunks.append(chunk[: max(0, max_bytes - (size - len(chunk)))])
                            truncated = True
                            break
                        chunks.append(chunk)
                return response, b"".join(chunks), truncated
        except FetchError:
            raise
        except httpx.TimeoutException as exc:
            raise FetchError("timeout") from exc
        except httpx.ConnectError as exc:
            raise FetchError("blocked_address" if "blocked" in str(exc) else "connect_failed") from exc
        except httpx.HTTPError as exc:
            raise FetchError("network_error") from exc

    def _finish(self, url: str, response: httpx.Response, body: bytes, truncated: bool, kind: str) -> FetchResult:
        status = response.status_code
        if status in (401, 403, 407):
            raise FetchError("captcha_or_login", status)
        if status == 429:
            raise FetchError("rate_limited", status)
        if status in (404, 410):
            raise FetchError("not_found", status)
        if status >= 500:
            raise FetchError("server_error", status)
        if status >= 300:
            raise FetchError("http_error", status)
        content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
        if kind == "html" and content_type not in _HTML_TYPES:
            raise FetchError("not_html", status)
        if kind == "json":
            if truncated:
                raise FetchError("too_large", status)
            if content_type not in _JSON_TYPES:
                raise FetchError("not_json", status)
        encoding = response.charset_encoding or "utf-8"
        try:
            text = body.decode(encoding, errors="replace")
        except LookupError:
            text = body.decode("utf-8", errors="replace")
        if kind == "html" and (_CAPTCHA_RE.search(text[:20000]) or _PASSWORD_INPUT_RE.search(text)):
            raise FetchError("captcha_or_login", status)
        return FetchResult(url=url, status=status, content_type=content_type, text=text, truncated=truncated)
