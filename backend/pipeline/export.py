"""Export the email pipeline's results so a fresh deployment can restore them without re-crawling.

Usage (from backend/):
    python -m pipeline.export                 # writes data/email_results.json

The file holds, per startup (keyed by domain): mx_ok, mx_provider, generic_email; and per
founder (keyed by "<domain>|<founder name>"): email, email_status, email_confidence,
email_method, email_evidence_url and the ranked candidates. Only public pipeline output is
exported: no profile or outreach data. Personal addresses seen on crawled pages are never
written: each candidate's evidence is reduced to {pattern, url, count} (see redact_evidence).
Guessed candidate addresses and generic company inboxes are kept.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.domains import is_email
from app.models import EMAIL_STATUSES, Founder, Startup

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "email_results.json"
FORMAT_VERSION = 1
MX_PROVIDERS = {"google", "microsoft", "zoho", "other"}


def founder_key(domain: str, name: str) -> str:
    return f"{domain.strip().lower()}|{' '.join(name.split()).casefold()}"


def evidence_url(founder: Founder) -> str | None:
    """The founder's evidence page; for rows stored before it was recorded on `likely` decisions,
    the first page cited by the chosen candidate (no network: read from the stored candidates)."""
    if founder.email_evidence_url:
        return founder.email_evidence_url
    for cand in founder.email_candidates or []:
        if founder.email and cand.get("address") == founder.email:
            urls = [e.get("url") for e in cand.get("evidence") or [] if e.get("url")]
            return urls[0] if urls else None
    return None


def redact_evidence(candidate: dict) -> dict:
    """The candidate with its evidence reduced to the inferred pattern, the page and how many
    personal addresses on that page supported it. The addresses themselves are dropped."""
    counts: dict[str, int] = {}
    for e in candidate.get("evidence") or []:
        url = e.get("url")
        if url:
            counts[url] = counts.get(url, 0) + int(e.get("count", 1))
    evidence = [{"pattern": candidate.get("pattern"), "url": url, "count": n} for url, n in counts.items()]
    return {**candidate, "evidence": evidence}


def export_results(db: Session) -> dict:
    startups: dict[str, dict] = {}
    founders: dict[str, dict] = {}
    for s in db.scalars(select(Startup).options(joinedload(Startup.founders)).order_by(Startup.id)).unique():
        startups[s.domain.lower()] = {"mx_ok": s.mx_ok, "mx_provider": s.mx_provider, "generic_email": s.generic_email}
        for f in s.founders:
            founders[founder_key(s.domain, f.name)] = {
                "name": f.name,
                "email": f.email,
                "email_status": f.email_status,
                "email_confidence": f.email_confidence,
                "email_method": f.email_method,
                "email_evidence_url": evidence_url(f),
                "candidates": [redact_evidence(c) for c in f.email_candidates or []],
            }
    return {
        "format": FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "startups": startups,
        "founders": founders,
    }


def write_results(db: Session, path: Path = DEFAULT_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(export_results(db), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


@dataclass
class ApplyReport:
    startups_updated: int = 0
    founders_updated: int = 0
    unmatched: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def apply_results(db: Session, data: dict) -> ApplyReport:
    """Write exported results onto the matching startups/founders. Unknown keys are reported, not fatal."""
    if data.get("format") != FORMAT_VERSION:
        raise ValueError(f"Unsupported email_results format: {data.get('format')!r}")
    report = ApplyReport()
    by_domain = {s.domain.lower(): s for s in db.scalars(select(Startup).options(joinedload(Startup.founders))).unique()}

    for domain, values in data.get("startups", {}).items():
        s = by_domain.get(domain.lower())
        if s is None:
            report.unmatched.append(f"startup {domain}")
            continue
        s.mx_ok = values.get("mx_ok")
        provider = values.get("mx_provider")
        s.mx_provider = provider if provider in MX_PROVIDERS else None
        generic = values.get("generic_email")
        if generic and is_email(generic):
            s.generic_email = generic
        report.startups_updated += 1

    founders = {founder_key(s.domain, f.name): f for s in by_domain.values() for f in s.founders}
    for key, values in data.get("founders", {}).items():
        f = founders.get(key)
        if f is None:
            report.unmatched.append(f"founder {key}")
            continue
        status = values.get("email_status")
        email = values.get("email")
        if status not in EMAIL_STATUSES or (email is not None and not is_email(email)):
            report.skipped.append(f"founder {key}: invalid status or address")
            continue
        f.email = email
        f.email_status = status
        f.email_confidence = float(values.get("email_confidence") or 0.0)
        f.email_method = values.get("email_method")
        f.email_evidence_url = values.get("email_evidence_url")
        candidates = values.get("candidates") or []
        f.email_candidates_json = json.dumps(candidates) if candidates else None
        report.founders_updated += 1
    db.flush()
    return report


def apply_file(db: Session, path: Path = DEFAULT_PATH) -> ApplyReport | None:
    if not path.exists():
        return None
    return apply_results(db, json.loads(path.read_text(encoding="utf-8")))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=DEFAULT_PATH)
    args = parser.parse_args(argv)

    from app.database import SessionLocal, init_db

    init_db()
    with SessionLocal() as db:
        path = write_results(db, args.out)
        data = json.loads(path.read_text(encoding="utf-8"))
    print(f"Exported {len(data['startups'])} startups and {len(data['founders'])} founders to {path}")


if __name__ == "__main__":
    main()
