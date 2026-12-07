"""MX lookup with dnspython and mail-provider classification."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import dns.exception
import dns.resolver

Provider = Literal["google", "microsoft", "zoho", "other"]
DNS_LIFETIME = 10.0

# Suffixes of MX hostnames run by each provider.
_PROVIDER_SUFFIXES: dict[str, tuple[str, ...]] = {
    "google": ("google.com", "googlemail.com"),
    "microsoft": ("outlook.com", "office365.us", "outlook.cn"),
    "zoho": ("zoho.com", "zoho.in", "zoho.eu", "zoho.com.au", "zoho.jp", "zohomail.com"),
}


@dataclass
class MxResult:
    domain: str
    ok: bool
    hosts: list[str] = field(default_factory=list)  # by preference, best first
    provider: Provider | None = None
    error: str | None = None


def classify_provider(hosts: list[str]) -> Provider:
    for provider, suffixes in _PROVIDER_SUFFIXES.items():
        for host in hosts:
            host = host.lower().rstrip(".")
            if any(host == s or host.endswith("." + s) for s in suffixes):
                return provider  # type: ignore[return-value]
    return "other"


def lookup_mx(domain: str) -> MxResult:
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=DNS_LIFETIME)
    except dns.resolver.NXDOMAIN:
        return MxResult(domain, ok=False, error="domain does not exist (NXDOMAIN)")
    except dns.resolver.NoAnswer:
        return MxResult(domain, ok=False, error="no MX records")
    except dns.resolver.NoNameservers:
        return MxResult(domain, ok=False, error="no nameserver answered")
    except dns.exception.Timeout:
        return MxResult(domain, ok=False, error="DNS timeout")
    except dns.exception.DNSException as exc:
        return MxResult(domain, ok=False, error=f"DNS error: {exc.__class__.__name__}")

    records = sorted(answers, key=lambda r: r.preference)
    hosts = [r.exchange.to_text().rstrip(".").lower() for r in records]
    hosts = [h for h in hosts if h]
    if not hosts:  # RFC 7505 "null MX" (a single ".") means the domain accepts no mail
        return MxResult(domain, ok=False, error="null MX: domain accepts no mail")
    return MxResult(domain, ok=True, hosts=hosts, provider=classify_provider(hosts))
