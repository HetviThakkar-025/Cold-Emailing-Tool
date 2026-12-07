"""Polite same-domain crawler that collects addresses printed on a startup's own site.

- fetches only a fixed list of paths on https://<domain> (max 9 pages)
- obeys robots.txt (urllib.robotparser), one parser per host
- 1 request per 2 seconds per domain, 10 s timeout, clear User-Agent
- follows redirects only within the same domain; never follows page links
- no JavaScript rendering
- refuses LinkedIn/GitHub hosts outright
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import unquote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.domains import EMAIL_RE, email_domain, host_in_domain

USER_AGENT = "ProofrBot/0.1 (founder-research crawler; obeys robots.txt; 1 request per 2s)"
ROBOTS_AGENT = "ProofrBot"
PATHS = (
    "/", "/contact", "/about", "/team", "/careers", "/privacy", "/privacy-policy", "/terms",
    "/.well-known/security.txt",
)
MAX_PAGES = 9
TIMEOUT_S = 10.0
INTERVAL_S = 2.0
MAX_REDIRECTS = 3
MAX_BYTES = 2_000_000
FORBIDDEN_HOSTS = ("linkedin.com", "lnkd.in", "github.com", "githubusercontent.com", "github.io")

GENERIC_LOCALS = {
    # required by spec
    "info", "hello", "contact", "support", "careers", "hr", "sales", "team", "press", "security",
    "privacy", "legal", "admin",
    # other common role inboxes
    "noreply", "no-reply", "donotreply", "do-not-reply", "jobs", "hiring", "talent", "office",
    "enquiry", "enquiries", "inquiry", "inquiries", "billing", "accounts", "finance", "marketing",
    "partners", "partnerships", "media", "pr", "feedback", "grievance", "grievances", "compliance",
    "dpo", "abuse", "postmaster", "webmaster", "help", "care", "customercare", "ops", "founders",
    "investors", "ir", "mail", "hi", "hey", "community", "events", "business", "bd",
}

Kind = Literal["personal", "generic"]


def classify_address(address: str) -> Kind:
    local = address.split("@", 1)[0].lower().split("+", 1)[0]
    return "generic" if local in GENERIC_LOCALS else "personal"


@dataclass
class Sighting:
    address: str
    kind: Kind
    page_url: str


@dataclass
class CrawlResult:
    domain: str
    pages_fetched: int = 0
    blocked_by_robots: int = 0
    requests: int = 0
    off_domain_redirects: int = 0
    errors: list[str] = field(default_factory=list)
    sightings: list[Sighting] = field(default_factory=list)

    @property
    def personal(self) -> list[Sighting]:
        return [s for s in self.sightings if s.kind == "personal"]

    @property
    def generic(self) -> list[Sighting]:
        return [s for s in self.sightings if s.kind == "generic"]


class RateLimiter:
    """At most one request per `interval` seconds per key (domain)."""

    def __init__(self, interval: float, *, clock: Callable[[], float], sleep: Callable[[float], None]):
        self.interval = interval
        self.clock = clock
        self.sleep = sleep
        self._last: dict[str, float] = {}

    def wait(self, key: str) -> None:
        last = self._last.get(key)
        if last is not None:
            remaining = self.interval - (self.clock() - last)
            if remaining > 0:
                self.sleep(remaining)
        self._last[key] = self.clock()


class _TextAndMailto(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.mailto: list[str] = []
        self.text: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href.lower().startswith("mailto:"):
                target = unquote(href[7:].split("?", 1)[0])
                self.mailto += [a.strip() for a in target.split(",") if a.strip()]

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self.text.append(data)


def extract_addresses(body: str, content_type: str, domain: str) -> list[str]:
    """Addresses on `domain` (or its subdomains) from mailto: links and visible text."""
    found: list[str] = []
    if "html" in content_type or body.lstrip()[:1] == "<":
        parser = _TextAndMailto()
        parser.feed(body)
        parser.close()
        found += parser.mailto
        text = " ".join(parser.text)
    else:
        text = body
    found += [m.group(0) for m in EMAIL_RE.finditer(text)]
    out: list[str] = []
    for address in found:
        address = address.strip().strip(".").lower()
        if EMAIL_RE.fullmatch(address) and host_in_domain(email_domain(address), domain) and address not in out:
            out.append(address)
    return out


def _forbidden(host: str | None) -> bool:
    return any(host_in_domain(host, f) for f in FORBIDDEN_HOSTS)


class Crawler:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        interval: float = INTERVAL_S,
    ):
        self.client = client or httpx.Client(timeout=TIMEOUT_S)
        self.limiter = RateLimiter(interval, clock=clock, sleep=sleep)
        self._robots: dict[str, RobotFileParser] = {}

    # -- HTTP helpers -------------------------------------------------------
    def _request(self, domain: str, url: str, result: CrawlResult) -> httpx.Response | None:
        self.limiter.wait(domain)
        result.requests += 1
        try:
            return self.client.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1"},
                follow_redirects=False,
                timeout=TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            result.errors.append(f"{url}: {exc.__class__.__name__}")
            return None

    def _robots_for(self, domain: str, scheme: str, host: str, result: CrawlResult) -> RobotFileParser:
        key = f"{scheme}://{host}"
        if key in self._robots:
            return self._robots[key]
        parser = RobotFileParser()
        url = f"{key}/robots.txt"
        response = None
        for _ in range(MAX_REDIRECTS + 1):
            response = self._request(domain, url, result)
            if response is None or not response.is_redirect:
                break
            nxt = urljoin(url, response.headers.get("location", ""))
            if not host_in_domain(urlparse(nxt).hostname, domain):
                break
            url = nxt
        if response is None or response.status_code >= 500:
            parser.disallow_all = True  # cannot read the rules: be conservative
        elif response.status_code in (401, 403):
            parser.disallow_all = True
        elif response.status_code >= 300:
            parser.allow_all = True  # 404 etc: no rules
        else:
            parser.parse(response.text.splitlines())
        self._robots[key] = parser
        return parser

    def _allowed(self, domain: str, url: str, result: CrawlResult) -> bool:
        parsed = urlparse(url)
        parser = self._robots_for(domain, parsed.scheme, parsed.hostname or "", result)
        return parser.can_fetch(ROBOTS_AGENT, url)

    def _fetch(self, domain: str, url: str, result: CrawlResult) -> tuple[str, httpx.Response] | None:
        for _ in range(MAX_REDIRECTS + 1):
            host = urlparse(url).hostname
            if not host_in_domain(host, domain) or _forbidden(host):
                result.off_domain_redirects += 1
                return None
            if not self._allowed(domain, url, result):
                result.blocked_by_robots += 1
                return None
            response = self._request(domain, url, result)
            if response is None:
                return None
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            return url, response
        result.errors.append(f"{url}: too many redirects")
        return None

    # -- public -------------------------------------------------------------
    def crawl(self, domain: str) -> CrawlResult:
        domain = domain.lower()
        result = CrawlResult(domain)
        if _forbidden(domain):
            result.errors.append("refused: LinkedIn/GitHub hosts are never crawled")
            return result
        seen_urls: set[str] = set()
        seen: set[tuple[str, str]] = set()
        for path in PATHS[:MAX_PAGES]:
            fetched = self._fetch(domain, f"https://{domain}{path}", result)
            if fetched is None:
                continue
            final_url, response = fetched
            if response.status_code != 200 or final_url in seen_urls:
                continue
            content_type = response.headers.get("content-type", "").lower()
            if content_type and not any(t in content_type for t in ("text/html", "text/plain", "xhtml")):
                continue
            seen_urls.add(final_url)
            result.pages_fetched += 1
            body = response.content[:MAX_BYTES].decode(response.encoding or "utf-8", errors="replace")
            for address in extract_addresses(body, content_type, domain):
                if (address, final_url) not in seen:
                    seen.add((address, final_url))
                    result.sightings.append(Sighting(address, classify_address(address), final_url))
        return result
