"""Small, dependency-free helpers for domains, URLs and email addresses."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlparse

SourceKind = Literal["primary", "secondary"]

_DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$"
)
EMAIL_RE = re.compile(
    r"(?<![\w.+%-])([A-Za-z0-9][A-Za-z0-9._%+-]{0,63})@"
    r"((?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24})(?![\w-])"
)


def is_bare_domain(value: str) -> bool:
    """'sarvam.ai' -> True; 'https://sarvam.ai', 'sarvam.ai/about', 'localhost' -> False."""
    return bool(_DOMAIN_RE.fullmatch(value.strip().lower()))


def is_http_url(value: str) -> bool:
    try:
        parsed = urlparse(value.strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.hostname)


def host_in_domain(host: str | None, domain: str | None) -> bool:
    """True if `host` is `domain` or one of its subdomains (www.x.com, blog.x.com for x.com)."""
    if not host or not domain:
        return False
    host = host.lower().rstrip(".")
    domain = domain.lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


def url_in_domain(url: str | None, domain: str | None) -> bool:
    if not url:
        return False
    try:
        return host_in_domain(urlparse(url).hostname, domain)
    except ValueError:
        return False


def source_kind(url: str | None, domain: str | None) -> SourceKind | None:
    """'primary' when the source page is on the startup's own domain, else 'secondary'."""
    if not url or not domain:
        return None
    return "primary" if url_in_domain(url, domain) else "secondary"


def is_email(value: str) -> bool:
    return bool(EMAIL_RE.fullmatch(value.strip()))


def email_domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower()
