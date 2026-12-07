"""Load startups, founders and enrichment CSVs into the database.

Idempotent: rows are upserted by natural key (startup name; startup + founder name,
case-insensitive), CSV-derived fields are fully replaced on every run, and rows that
disappeared from the CSVs are removed (unless outreach history references them).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domains import email_domain, host_in_domain, is_bare_domain, is_email, is_http_url, url_in_domain
from .models import Founder, Outreach, Startup

STARTUP_COLUMNS = ("name", "domain", "sector", "city", "stage", "description", "source_url", "founded_year")
FOUNDER_COLUMNS = (
    "startup_name", "name", "role", "education", "past_companies", "city", "linkedin_url",
    "source_url", "public_email", "public_email_source_url",
)
ENRICHED_COLUMNS = ("startup_name", "name", "education", "past_companies", "source_url")
GENERIC_PREFIX = "GENERIC:"
SEED_METHOD_PREFIX = "seed:"


@dataclass
class Skip:
    file: str
    line: int
    reason: str


@dataclass
class LoadReport:
    startups_loaded: int = 0
    founders_loaded: int = 0
    skipped: list[Skip] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    generic_emails: int = 0
    personal_public_emails: int = 0
    enriched: int = 0
    enriched_nothing_to_fill: int = 0
    enriched_empty: int = 0
    enriched_unmatched: int = 0
    enriched_unmatched_rows: list[str] = field(default_factory=list)
    removed_startups: int = 0
    removed_founders: int = 0
    source_kinds: dict[str, int] = field(default_factory=dict)
    # startup ids that already received a generic inbox during this run
    _generic_set: set[int] = field(default_factory=set, repr=False)

    def format(self) -> str:
        lines = [
            "Load report",
            f"  startups loaded:   {self.startups_loaded}",
            f"  founders loaded:   {self.founders_loaded}",
            f"  rows skipped:      {len(self.skipped)}",
        ]
        lines += [f"    - {s.file}:{s.line}: {s.reason}" for s in self.skipped]
        lines += [
            f"  source kinds:      " + ", ".join(f"{k}={v}" for k, v in sorted(self.source_kinds.items())),
            f"  generic inboxes:   {self.generic_emails} (stored on startups, not founders)",
            f"  personal emails:   {self.personal_public_emails}",
            f"  enriched founders: {self.enriched}",
            f"  enriched rows with nothing to fill (founder already had both fields): {self.enriched_nothing_to_fill}",
            f"  enriched rows with no data (blank education and past_companies): {self.enriched_empty}",
            f"  enriched rows matching no founder:  {self.enriched_unmatched}",
        ]
        lines += [f"    - {r}" for r in self.enriched_unmatched_rows]
        if self.removed_startups or self.removed_founders:
            lines.append(f"  removed (no longer in CSV): {self.removed_startups} startups, {self.removed_founders} founders")
        if self.warnings:
            lines.append(f"  warnings: {len(self.warnings)}")
            lines += [f"    - {w}" for w in self.warnings]
        return "\n".join(lines)


def _key(value: str) -> str:
    return " ".join(value.split()).casefold()


def _clean(row: dict[str, str | None], columns: tuple[str, ...]) -> dict[str, str | None]:
    out = {}
    for col in columns:
        value = (row.get(col) or "").strip()
        out[col] = value or None
    return out


def _read(path: Path, columns: tuple[str, ...], report: LoadReport) -> list[tuple[int, dict[str, str | None]]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in columns if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing columns {missing}")
        rows = []
        for row in reader:
            rows.append((reader.line_num, _clean(row, columns)))
        return rows


def _require(row: dict, fields: tuple[str, ...]) -> str | None:
    missing = [f for f in fields if not row.get(f)]
    return f"missing required field(s): {', '.join(missing)}" if missing else None


# --------------------------------------------------------------------------
# Startups
# --------------------------------------------------------------------------
def _validate_startup(row: dict) -> str | None:
    if reason := _require(row, ("name", "domain", "source_url")):
        return reason
    if not is_bare_domain(row["domain"]):
        return f"domain must be a bare domain without scheme or path: {row['domain']!r}"
    if not is_http_url(row["source_url"]):
        return f"source_url must be an http(s) URL: {row['source_url']!r}"
    return None


def _year(value: str | None, report: LoadReport, where: str) -> int | None:
    if value is None:
        return None
    if value.isdigit() and 1900 <= int(value) <= date.today().year:
        return int(value)
    report.warnings.append(f"{where}: founded_year {value!r} is not a valid year; stored as null")
    return None


def _load_startups(db: Session, path: Path, report: LoadReport) -> dict[str, Startup]:
    existing = {_key(s.name): s for s in db.scalars(select(Startup))}
    loaded: dict[str, Startup] = {}
    for line, row in _read(path, STARTUP_COLUMNS, report):
        if reason := _validate_startup(row):
            report.skipped.append(Skip(path.name, line, reason))
            continue
        key = _key(row["name"])
        if key in loaded:
            report.skipped.append(Skip(path.name, line, f"duplicate startup name {row['name']!r}"))
            continue
        startup = existing.get(key) or Startup(name=row["name"])
        domain = row["domain"].lower()
        if startup.domain and startup.domain != domain:
            # MX facts belong to the old domain.
            startup.mx_ok = None
            startup.mx_provider = None
        startup.name = row["name"]
        startup.domain = domain
        for col in ("sector", "city", "stage", "description", "source_url"):
            setattr(startup, col, row[col])
        startup.founded_year = _year(row["founded_year"], report, f"{path.name}:{line}")
        db.add(startup)
        loaded[key] = startup
        kind = startup.source_kind or "unknown"
        report.source_kinds[f"startup_{kind}"] = report.source_kinds.get(f"startup_{kind}", 0) + 1
    db.flush()
    report.startups_loaded = len(loaded)
    return loaded


# --------------------------------------------------------------------------
# Founders
# --------------------------------------------------------------------------
def _validate_founder(row: dict, startups: dict[str, Startup]) -> str | None:
    if reason := _require(row, ("startup_name", "name", "source_url")):
        return reason
    if not is_http_url(row["source_url"]):
        return f"source_url must be an http(s) URL: {row['source_url']!r}"
    if _key(row["startup_name"]) not in startups:
        return f"startup_name {row['startup_name']!r} matches no loaded startup"
    if row["linkedin_url"] and not is_http_url(row["linkedin_url"]):
        return f"linkedin_url must be an http(s) URL: {row['linkedin_url']!r}"
    return None


def _clear_seed_email(founder: Founder) -> None:
    if (founder.email_method or "").startswith(SEED_METHOD_PREFIX):
        founder.email = None
        founder.email_status = "unknown"
        founder.email_confidence = 0.0
        founder.email_method = None
        founder.email_evidence_url = None


def _apply_public_email(founder: Founder, startup: Startup, row: dict, report: LoadReport, where: str) -> None:
    raw = row["public_email"]
    if raw is None:
        _clear_seed_email(founder)
        return
    source = row["public_email_source_url"]
    if raw.upper().startswith(GENERIC_PREFIX):
        address = raw[len(GENERIC_PREFIX):].strip().lower()
        if not is_email(address):
            report.warnings.append(f"{where}: ignored invalid generic email {raw!r}")
            return
        if founder.email and founder.email.lower() == address:
            _clear_seed_email(founder)  # a shared inbox must never sit on a founder
            founder.email = None
        if startup.generic_email and startup.generic_email != address and startup.id in report._generic_set:
            report.warnings.append(
                f"{where}: {startup.name} already has generic inbox {startup.generic_email}; ignored {address}"
            )
            return
        if startup.id not in report._generic_set:
            report._generic_set.add(startup.id)
            report.generic_emails += 1
        startup.generic_email = address
        return

    address = raw.strip()
    if not is_email(address):
        report.warnings.append(f"{where}: ignored invalid public_email {raw!r}")
        _clear_seed_email(founder)
        return
    if not source or not is_http_url(source):
        report.warnings.append(f"{where}: ignored public_email without an http(s) public_email_source_url")
        _clear_seed_email(founder)
        return
    founder.email = address
    founder.email_evidence_url = source
    on_company_page = url_in_domain(source, startup.domain) and host_in_domain(email_domain(address), startup.domain)
    if on_company_page:
        founder.email_status = "verified"
        founder.email_confidence = 0.95
        founder.email_method = f"{SEED_METHOD_PREFIX} printed on company page"
    else:
        founder.email_status = "unknown"
        founder.email_confidence = 0.5
        founder.email_method = f"{SEED_METHOD_PREFIX} published on a third-party page"
    report.personal_public_emails += 1


def _load_founders(
    db: Session, path: Path, startups: dict[str, Startup], report: LoadReport
) -> dict[tuple[str, str], Founder]:
    existing = {
        (f.startup_id, _key(f.name)): f
        for f in db.scalars(select(Founder))
    }
    loaded: dict[tuple[str, str], Founder] = {}
    for line, row in _read(path, FOUNDER_COLUMNS, report):
        where = f"{path.name}:{line}"
        if reason := _validate_founder(row, startups):
            report.skipped.append(Skip(path.name, line, reason))
            continue
        startup = startups[_key(row["startup_name"])]
        key = (_key(row["startup_name"]), _key(row["name"]))
        if key in loaded:
            report.skipped.append(Skip(path.name, line, f"duplicate founder {row['name']!r} at {row['startup_name']!r}"))
            continue
        founder = existing.get((startup.id, _key(row["name"]))) or Founder(name=row["name"], startup=startup)
        founder.name = row["name"]
        for col in ("role", "education", "past_companies", "city", "linkedin_url", "source_url"):
            setattr(founder, col, row[col])
        founder.enrichment_source_url = None  # recomputed by the enrichment pass
        founder.enriched_fields = None
        _apply_public_email(founder, startup, row, report, where)
        db.add(founder)
        loaded[key] = founder
        kind = founder.source_kind or "unknown"
        report.source_kinds[f"founder_{kind}"] = report.source_kinds.get(f"founder_{kind}", 0) + 1
    db.flush()
    report.founders_loaded = len(loaded)
    return loaded


# --------------------------------------------------------------------------
# Enrichment (fill-only-if-empty)
# --------------------------------------------------------------------------
def _enrich(db: Session, path: Path, founders: dict[tuple[str, str], Founder], report: LoadReport) -> None:
    for line, row in _read(path, ENRICHED_COLUMNS, report):
        if reason := _require(row, ("startup_name", "name")):
            report.skipped.append(Skip(path.name, line, reason))
            continue
        has_data = bool(row["education"] or row["past_companies"])
        if has_data and not row["source_url"]:
            report.skipped.append(Skip(path.name, line, "has education/past_companies but no source_url"))
            continue
        if row["source_url"] and not is_http_url(row["source_url"]):
            report.skipped.append(Skip(path.name, line, f"source_url must be an http(s) URL: {row['source_url']!r}"))
            continue
        founder = founders.get((_key(row["startup_name"]), _key(row["name"])))
        if founder is None:
            report.enriched_unmatched += 1
            report.enriched_unmatched_rows.append(f"{path.name}:{line}: {row['name']} @ {row['startup_name']}")
            continue
        if not has_data:
            report.enriched_empty += 1
            continue
        filled: list[str] = []
        for col in ("education", "past_companies"):
            if row[col] and not getattr(founder, col):
                setattr(founder, col, row[col])
                filled.append(col)
        if filled:
            founder.enrichment_source_url = row["source_url"]
            founder.enriched_fields = ",".join(filled)
            report.enriched += 1
        else:
            report.enriched_nothing_to_fill += 1


# --------------------------------------------------------------------------
# Stale rows
# --------------------------------------------------------------------------
def _remove_stale(db: Session, startups: dict[str, Startup], founders: dict, report: LoadReport) -> None:
    keep_founders = {id(f) for f in founders.values()}
    with_outreach = set(db.scalars(select(Outreach.founder_id)))
    for founder in db.scalars(select(Founder)).all():
        if id(founder) in keep_founders:
            continue
        if founder.id in with_outreach:
            report.warnings.append(f"kept {founder.name!r} (not in CSV) because outreach history references it")
            continue
        db.delete(founder)
        report.removed_founders += 1
    keep_startups = {id(s) for s in startups.values()}
    for startup in db.scalars(select(Startup)).all():
        if id(startup) in keep_startups:
            continue
        if any(f.id in with_outreach for f in startup.founders):
            report.warnings.append(f"kept startup {startup.name!r} (not in CSV) because outreach history references it")
            continue
        db.delete(startup)
        report.removed_startups += 1


def load_all(db: Session, data_dir: Path) -> LoadReport:
    report = LoadReport()
    startups = _load_startups(db, data_dir / "startups.csv", report)
    founders = _load_founders(db, data_dir / "founders.csv", startups, report)
    enriched_path = data_dir / "founders_enriched.csv"
    if enriched_path.exists():
        _enrich(db, enriched_path, founders, report)
    _remove_stale(db, startups, founders, report)
    db.commit()
    return report
