"""Load data/startups.csv and data/founders.csv into the SQLite database.

Usage (from backend/):  python seed.py [--reset]

founders.csv references startups by `startup_name` (matched to startups.name).
Rows are upserted by name, so re-running is safe.
"""

import argparse
import csv
import sys
from pathlib import Path

from sqlalchemy import select

from app.database import Base, SessionLocal, engine, init_db
from app.models import EMAIL_STATUSES, Founder, Startup

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

STARTUP_FIELDS = ("domain", "sector", "city", "stage", "description", "source_url")
FOUNDER_FIELDS = (
    "role", "education", "past_companies", "city", "linkedin_url",
    "source_url", "email", "email_status", "email_confidence", "email_method",
)


def read_csv(name: str) -> list[dict[str, str]]:
    with open(DATA_DIR / name, newline="", encoding="utf-8") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def seed() -> None:
    db = SessionLocal()
    try:
        startups: dict[str, Startup] = {}
        for row in read_csv("startups.csv"):
            s = db.scalars(select(Startup).where(Startup.name == row["name"])).first() or Startup(name=row["name"])
            for field in STARTUP_FIELDS:
                setattr(s, field, row.get(field, ""))
            db.add(s)
            startups[s.name] = s
        db.flush()

        n_founders = 0
        for row in read_csv("founders.csv"):
            startup = startups.get(row["startup_name"]) or db.scalars(
                select(Startup).where(Startup.name == row["startup_name"])
            ).first()
            if startup is None:
                print(f"skip founder {row['name']!r}: unknown startup {row['startup_name']!r}", file=sys.stderr)
                continue
            f = db.scalars(
                select(Founder).where(Founder.name == row["name"], Founder.startup_id == startup.id)
            ).first() or Founder(name=row["name"], startup_id=startup.id)
            for field in FOUNDER_FIELDS:
                setattr(f, field, row.get(field, ""))
            f.email_confidence = float(row.get("email_confidence") or 0)
            if f.email_status not in EMAIL_STATUSES:
                f.email_status = "unknown"
            db.add(f)
            n_founders += 1

        db.commit()
        print(f"Seeded {len(startups)} startups and {n_founders} founders.")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="drop and recreate all tables first")
    args = parser.parse_args()
    if args.reset:
        Base.metadata.drop_all(bind=engine)
    init_db()
    seed()
