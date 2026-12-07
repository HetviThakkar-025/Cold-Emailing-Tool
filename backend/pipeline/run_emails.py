"""Find founder email addresses for every startup in the database.

Usage (from backend/):
    python -m pipeline.run_emails                 # MX + crawl + status rules
    python -m pipeline.run_emails --smtp          # also RCPT-check (needs outbound port 25)
    python -m pipeline.run_emails --domain sarvam.ai --domain bolna.ai

Writes data/email_report.md. Never sends email, never touches LinkedIn/GitHub/APIs.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmailSighting, Founder, Startup

from .crawl import Crawler, CrawlResult
from .mx import MxResult, lookup_mx
from .report import PipelineStats, write_report
from .smtp_check import SmtpDomainResult, run_smtp_checks
from .status import build_evidence, decide

log = logging.getLogger("pipeline")
DEFAULT_REPORT = Path(__file__).resolve().parents[2] / "data" / "email_report.md"
GENERIC_PREFERENCE = ("hello", "info", "contact", "team", "founders")
SMTP_CANDIDATES_PER_FOUNDER = 3


def _pick_generic(result: CrawlResult) -> str | None:
    addresses = [s.address for s in result.generic]
    for local in GENERIC_PREFERENCE:
        for address in addresses:
            if address.split("@", 1)[0] == local:
                return address
    return addresses[0] if addresses else None


def _is_seed_verified(founder: Founder) -> bool:
    return founder.email_status == "verified" and (founder.email_method or "").startswith("seed:")


def _process_startup(db: Session, startup: Startup, mx: MxResult, crawl: CrawlResult) -> None:
    startup.mx_ok = mx.ok
    startup.mx_provider = mx.provider if mx.ok else None

    startup.sightings.clear()
    for s in crawl.sightings:
        startup.sightings.append(EmailSighting(address=s.address, kind=s.kind, page_url=s.page_url))
    if startup.generic_email is None:
        startup.generic_email = _pick_generic(crawl)

    names = [f.name for f in startup.founders]
    evidence = build_evidence(startup.domain, mx.ok, crawl.sightings, names, mx.error)
    for founder in startup.founders:
        decision = decide(founder.name, evidence)
        if _is_seed_verified(founder) and decision.status != "verified":
            continue  # an address the CSV proved on a company page stays verified
        founder.email = decision.email
        founder.email_status = decision.status
        founder.email_confidence = decision.confidence
        founder.email_method = decision.method
        founder.email_evidence_url = decision.evidence_url
        founder.email_candidates_json = json.dumps(decision.candidates) if decision.candidates else None


def _apply_smtp(db: Session, startup: Startup, result: SmtpDomainResult) -> None:
    for founder in startup.founders:
        if founder.email_status == "verified" or not founder.email_candidates_json:
            continue
        candidates = founder.email_candidates
        if result.catch_all:
            founder.email_status = "catch_all"
            founder.email_confidence = min(founder.email_confidence, 0.5)
            founder.email_method = f"{founder.email_method}; SMTP: domain accepts any address (catch-all)"
            continue
        if result.catch_all is None:
            continue  # probe got a temporary failure: no conclusion
        checked = []
        for c in candidates:
            if c["address"] in result.results:
                c["smtp"] = result.results[c["address"]]
                checked.append(c)
        founder.email_candidates_json = json.dumps(candidates)
        accepted = [c for c in checked if c["smtp"] == "accepted"]
        if accepted:
            best = min(accepted, key=lambda c: c["rank"])
            founder.email = best["address"]
            founder.email_status = "likely"
            founder.email_confidence = max(founder.email_confidence, 0.85)
            founder.email_method = "SMTP RCPT accepted (domain is not catch-all)"
        elif checked and all(c["smtp"] == "rejected" for c in checked):
            founder.email = None
            founder.email_status = "unknown"
            founder.email_confidence = 0.0
            founder.email_method = "SMTP rejected every checked candidate"


def run_pipeline(
    db: Session,
    *,
    crawler: Crawler | None = None,
    lookup: Callable[[str], MxResult] = lookup_mx,
    smtp: bool = False,
    smtp_port: int = 25,
    smtp_sleep: Callable[[float], None] = time.sleep,
    smtp_kwargs: dict | None = None,
    domains: list[str] | None = None,
) -> PipelineStats:
    crawler = crawler or Crawler()
    stats = PipelineStats()
    stmt = select(Startup).order_by(Startup.id)
    startups = [s for s in db.scalars(stmt) if not domains or s.domain in {d.lower() for d in domains}]
    mx_by_startup: dict[int, MxResult] = {}

    for startup in startups:
        log.info("domain %s", startup.domain)
        mx = lookup(startup.domain)
        crawl = crawler.crawl(startup.domain)
        _process_startup(db, startup, mx, crawl)
        db.commit()  # keep progress if the run is interrupted
        mx_by_startup[startup.id] = mx

        stats.domains_processed += 1
        if mx.ok:
            stats.mx_ok += 1
            stats.providers[mx.provider] += 1
        stats.pages_fetched += crawl.pages_fetched
        stats.robots_blocked += crawl.blocked_by_robots
        stats.requests += crawl.requests
        stats.crawl_errors += len(crawl.errors)
        stats.personal_found += len({s.address for s in crawl.personal})
        stats.generic_found += len({s.address for s in crawl.generic})

    if smtp:
        jobs = []
        by_domain = {}
        for startup in startups:
            mx = mx_by_startup[startup.id]
            if not mx.ok:
                continue
            addresses: list[str] = []
            for founder in startup.founders:
                if founder.email_status == "verified":
                    continue
                for c in founder.email_candidates[:SMTP_CANDIDATES_PER_FOUNDER]:
                    if c["address"] not in addresses:
                        addresses.append(c["address"])
            if addresses:
                jobs.append((startup.domain, mx.hosts[0], addresses))
                by_domain[startup.domain] = startup
        summary, results = run_smtp_checks(jobs, port=smtp_port, sleep=smtp_sleep, **(smtp_kwargs or {}))
        for result in results:
            _apply_smtp(db, by_domain[result.domain], result)
        db.commit()
        catch_all = sum(1 for r in results if r.catch_all)
        stats.smtp = summary if summary == "port 25 blocked" else f"{summary}; catch-all domains: {catch_all}"

    for startup in startups:
        for founder in startup.founders:
            stats.statuses[founder.email_status] += 1
    return stats


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--smtp", action="store_true", help="RCPT-check candidates over port 25 (off by default)")
    parser.add_argument("--domain", action="append", help="only process this domain (repeatable)")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")

    from app.database import SessionLocal, init_db

    init_db()
    with SessionLocal() as db:
        stats = run_pipeline(db, smtp=args.smtp, domains=args.domain)
    path = write_report(stats, args.report)
    print(f"Report written to {path}")


if __name__ == "__main__":
    main()
