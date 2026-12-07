"""data/email_report.md writer. Every number comes from the run's own counters."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class PipelineStats:
    domains_processed: int = 0
    mx_ok: int = 0
    providers: Counter = field(default_factory=Counter)
    pages_fetched: int = 0
    robots_blocked: int = 0
    requests: int = 0
    crawl_errors: int = 0
    personal_found: int = 0
    generic_found: int = 0
    statuses: Counter = field(default_factory=Counter)
    smtp: str = "not run"
    notes: list[str] = field(default_factory=list)


STATUS_ORDER = ("verified", "likely", "catch_all", "unknown")


def render(stats: PipelineStats) -> str:
    provider_rows = "\n".join(f"| {p} | {n} |" for p, n in sorted(stats.providers.items())) or "| (none) | 0 |"
    status_rows = "\n".join(f"| {s} | {stats.statuses.get(s, 0)} |" for s in STATUS_ORDER)
    lines = [
        "# Email discovery report",
        "",
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by `python -m pipeline.run_emails`.",
        "",
        "## Domains",
        "",
        "| metric | count |",
        "| --- | --- |",
        f"| domains processed | {stats.domains_processed} |",
        f"| MX ok | {stats.mx_ok} |",
        "",
        "### MX provider",
        "",
        "| provider | domains |",
        "| --- | --- |",
        provider_rows,
        "",
        "## Crawl",
        "",
        "| metric | count |",
        "| --- | --- |",
        f"| pages fetched | {stats.pages_fetched} |",
        f"| pages blocked by robots.txt | {stats.robots_blocked} |",
        f"| HTTP requests (incl. robots.txt, redirects) | {stats.requests} |",
        f"| request errors | {stats.crawl_errors} |",
        f"| personal addresses found | {stats.personal_found} |",
        f"| generic addresses found | {stats.generic_found} |",
        "",
        "## Founders by email status",
        "",
        "| status | founders |",
        "| --- | --- |",
        status_rows,
        "",
        "## SMTP check",
        "",
        stats.smtp,
        "",
    ]
    if stats.notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in stats.notes] + [""]
    return "\n".join(lines)


def write_report(stats: PipelineStats, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(stats), encoding="utf-8")
    return path
