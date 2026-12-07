"""Load data/startups.csv, data/founders.csv and data/founders_enriched.csv.

Usage (from backend/):  python seed.py [--data-dir PATH] [--reset]

Re-running is safe: rows are upserted by name and CSV fields are replaced, so there
are no duplicates. See app/loader.py for the validation and matching rules.
"""

import argparse
from pathlib import Path

from app.database import Base, SessionLocal, engine, init_db
from app.loader import load_all

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument(
        "--reset", action="store_true",
        help="drop and recreate ALL tables first (also deletes your profile and outreach history)",
    )
    args = parser.parse_args()
    if args.reset:
        Base.metadata.drop_all(bind=engine)
    init_db()
    with SessionLocal() as db:
        report = load_all(db, args.data_dir)
    print(report.format())


if __name__ == "__main__":
    main()
