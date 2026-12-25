"""Reads what we need from an HTML page with the standard-library parser:
visible text (as lines), links with their text, mailto/tel links, JSON-LD
blocks, meta tags and whether a contact form exists. Scripts, styles and
hidden template content never become "visible text"."""

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from app.web.urls import normalize_url

_BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "section",
    "article", "header", "footer", "address", "table", "dd", "dt", "nav", "aside", "main", "form", "label",
}
_SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "iframe", "object", "canvas", "head"}
MAX_TEXT_CHARS = 200_000
MAX_LINKS = 1500


@dataclass
class Link:
    url: str
    text: str


@dataclass
class Page:
    url: str
    title: str = ""
    meta: dict[str, str] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    mailtos: list[str] = field(default_factory=list)
    tels: list[str] = field(default_factory=list)
    json_ld: list = field(default_factory=list)
    has_contact_form: bool = False

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


class _Parser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.page = Page(url=base_url)
        self.base = base_url
        self._skip = 0
        self._in_title = False
        self._title: list[str] = []
        self._buffer: list[str] = []
        self._chars = 0
        self._link_href: str | None = None
        self._link_text: list[str] = []
        self._in_jsonld = False
        self._jsonld: list[str] = []
        self._form_depth = 0
        self._form_has_message_field = False
        self._form_has_password = False

    def _flush(self) -> None:
        line = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
        self._buffer = []
        if line and self._chars < MAX_TEXT_CHARS:
            self.page.lines.append(line)
            self._chars += len(line)

    def handle_starttag(self, tag, attrs):
        attrs = {k.lower(): (v or "") for k, v in attrs}
        if tag == "base" and attrs.get("href"):
            self.base = normalize_url(attrs["href"], self.base) or self.base
        if tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._jsonld = []
            return
        if tag in _SKIP_TAGS:
            self._skip += 1
            if tag == "head":
                self._skip -= 1  # head itself is fine; title/meta are read below
            else:
                return
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key in ("og:site_name", "og:title", "description", "og:description", "application-name") and attrs.get("content"):
                self.page.meta[key] = attrs["content"].strip()[:500]
        if self._skip:
            return
        if tag in _BLOCK_TAGS:
            self._flush()
        if tag == "a":
            href = attrs.get("href", "").strip()
            low = href.lower()
            if low.startswith("mailto:"):
                address = href[7:].split("?")[0].strip()
                if address:
                    self.page.mailtos.append(address)
            elif low.startswith("tel:"):
                self.page.tels.append(href[4:].strip())
            self._link_href = href
            self._link_text = []
        if tag == "form":
            self._form_depth += 1
            self._form_has_message_field = False
            self._form_has_password = False
        if self._form_depth:
            input_type = attrs.get("type", "text").lower()
            if tag == "textarea" or (tag == "input" and input_type == "email"):
                self._form_has_message_field = True
            if tag == "input" and input_type == "password":
                self._form_has_password = True

    def handle_endtag(self, tag):
        if tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            raw = "".join(self._jsonld).strip()
            if raw and len(self.page.json_ld) < 50:
                try:
                    self.page.json_ld.append(json.loads(raw))
                except ValueError:
                    pass
            return
        if tag in _SKIP_TAGS and tag != "head":
            self._skip = max(0, self._skip - 1)
            return
        if tag == "title":
            self._in_title = False
            self.page.title = re.sub(r"\s+", " ", "".join(self._title)).strip()[:300]
        if self._skip:
            return
        if tag == "a" and self._link_href is not None:
            url = normalize_url(self._link_href, self.base)
            if url and len(self.page.links) < MAX_LINKS:
                self.page.links.append(Link(url=url, text=re.sub(r"\s+", " ", "".join(self._link_text)).strip()[:200]))
            self._link_href = None
        if tag == "form" and self._form_depth:
            self._form_depth -= 1
            # A contact form: a message or email field and no password (login).
            if self._form_has_message_field and not self._form_has_password:
                self.page.has_contact_form = True
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._in_jsonld:
            if sum(len(x) for x in self._jsonld) < 500_000:
                self._jsonld.append(data)
            return
        if self._in_title:
            self._title.append(data)
            return
        if self._skip:
            return
        self._buffer.append(data)
        if self._link_href is not None:
            self._link_text.append(data)

    def close(self):
        super().close()
        self._flush()


def parse_html(html: str, url: str) -> Page:
    parser = _Parser(url)
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed markup: keep what was read so far
        parser._flush()
    page = parser.page
    page.mailtos = list(dict.fromkeys(page.mailtos))
    page.tels = list(dict.fromkeys(page.tels))
    return page


def iter_json_ld(page: Page):
    """Yields every JSON-LD object, including those inside @graph and lists."""
    stack = list(page.json_ld)
    seen = 0
    while stack and seen < 2000:
        node = stack.pop(0)
        seen += 1
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            yield node
            graph = node.get("@graph")
            if isinstance(graph, list):
                stack.extend(graph)


def json_ld_types(node: dict) -> set[str]:
    value = node.get("@type")
    values = value if isinstance(value, list) else [value]
    return {str(v).split("/")[-1].lower() for v in values if v}
