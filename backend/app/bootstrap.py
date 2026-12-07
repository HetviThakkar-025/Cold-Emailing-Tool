"""First-start seeding for deployments whose disk starts empty (free hosts reset it).

If the database has no startups, load data/*.csv and then apply data/email_results.json
(written by `python -m pipeline.export`) so founder emails appear without re-running the crawler.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import ROOT_DIR
from .loader import load_all
from .models import Startup

log = logging.getLogger("proofr.bootstrap")
DATA_DIR = ROOT_DIR / "data"


def bootstrap_if_empty(db: Session, data_dir: Path = DATA_DIR) -> bool:
    """Returns True if it seeded. Never raises: a failed seed leaves an empty but working app."""
    if db.scalar(select(func.count(Startup.id))):
        return False
    if not (data_dir / "startups.csv").exists():
        log.warning("database is empty and %s has no startups.csv; skipping seed", data_dir)
        return False
    from pipeline.export import apply_results  # pipeline lives next to app/ in backend/

    results = None
    results_path = data_dir / "email_results.json"
    if results_path.exists():
        try:
            results = json.loads(results_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.exception("could not read %s; loading CSVs without email results", results_path)

    try:
        report = load_all(db, data_dir)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("seeding from %s failed", data_dir)
        return False

    applied = None
    if results is not None:
        try:
            applied = apply_results(db, results)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("applying %s failed; founders keep their CSV emails", results_path)
    log.warning(
        "seeded %d startups, %d founders%s",
        report.startups_loaded,
        report.founders_loaded,
        f"; email results applied to {applied.founders_updated} founders" if applied else "; no email results applied",
    )
    return True
