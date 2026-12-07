"""Seeding: validation, idempotency, GENERIC inboxes, enrichment, source_kind, migration."""

import csv
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import Session

from app.database import init_db
from app.loader import ENRICHED_COLUMNS, FOUNDER_COLUMNS, STARTUP_COLUMNS, load_all
from app.models import Founder, Outreach, Startup
from app.schemas import FounderOut, StartupOut

REPO_DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'seed.db').as_posix()}")
    init_db(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})


def startup(name, domain, **kw):
    return {"name": name, "domain": domain, "source_url": f"https://{domain}/about", **kw}


def founder(startup_name, name, **kw):
    return {"startup_name": startup_name, "name": name, "source_url": "https://news.example.org/story", **kw}


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    write_csv(d / "startups.csv", STARTUP_COLUMNS, [
        startup("Acme Robotics", "acme.example", founded_year="2021", city="Pune"),
        startup("Ledgerly", "ledgerly.example", source_url="https://press.example.org/ledgerly"),
    ])
    write_csv(d / "founders.csv", FOUNDER_COLUMNS, [
        founder("Acme Robotics", "Asha Rao", role="CEO", education="IIT Bombay",
                source_url="https://www.acme.example/team"),
        founder("acme robotics ", "Ravi Iyer", role="CTO"),
        founder("Ledgerly", "Vikram Shah", public_email="GENERIC: hello@ledgerly.example",
                public_email_source_url="https://ledgerly.example/contact"),
    ])
    write_csv(d / "founders_enriched.csv", ENRICHED_COLUMNS, [
        {"startup_name": "ACME ROBOTICS", "name": "asha rao", "education": "SHOULD NOT OVERWRITE",
         "past_companies": "Flipkart; GreyOrange", "source_url": "https://alumni.example.org/asha"},
        {"startup_name": "Acme Robotics", "name": "Ravi Iyer", "education": "NIT Trichy",
         "past_companies": "", "source_url": "https://blog.example.org/ravi"},
        {"startup_name": "Nowhere Inc", "name": "Ghost Person", "education": "X",
         "past_companies": "", "source_url": "https://example.org/ghost"},
        {"startup_name": "Ledgerly", "name": "Vikram Shah", "education": "", "past_companies": "", "source_url": ""},
    ])
    return d


def counts(db):
    return db.scalar(select(func.count(Startup.id))), db.scalar(select(func.count(Founder.id)))


# ---------------------------------------------------------------- basics
def test_loads_and_reports(db, data_dir):
    report = load_all(db, data_dir)
    assert (report.startups_loaded, report.founders_loaded) == (2, 3)
    assert report.skipped == []
    assert counts(db) == (2, 3)
    acme = db.scalar(select(Startup).where(Startup.name == "Acme Robotics"))
    assert acme.founded_year == 2021 and acme.sector is None  # empty -> null
    assert "startups loaded:   2" in report.format()


def test_founders_match_startups_case_insensitive_and_trimmed(db, data_dir):
    load_all(db, data_dir)
    ravi = db.scalar(select(Founder).where(Founder.name == "Ravi Iyer"))
    assert ravi.startup.name == "Acme Robotics"


# ---------------------------------------------------------------- validation
def test_invalid_rows_are_skipped_with_reasons(db, data_dir):
    write_csv(data_dir / "startups.csv", STARTUP_COLUMNS, [
        startup("Acme Robotics", "acme.example"),
        startup("Schemey", "https://schemey.example"),
        startup("Pathy", "pathy.example/about"),
        {"name": "", "domain": "noname.example", "source_url": "https://noname.example"},
        startup("Ftp Co", "ftp.example", source_url="ftp://ftp.example/file"),
        startup("acme robotics", "dupe.example"),
    ])
    write_csv(data_dir / "founders.csv", FOUNDER_COLUMNS, [
        founder("Acme Robotics", "Asha Rao"),
        founder("Schemey", "Lost Founder"),
        founder("Acme Robotics", "", role="CEO"),
        founder("Acme Robotics", "No Source", source_url="not a url"),
        founder("Acme Robotics", "Asha Rao"),
    ])
    report = load_all(db, data_dir)
    reasons = [s.reason for s in report.skipped]
    assert any("bare domain" in r and "https://schemey.example" in r for r in reasons)
    assert any("bare domain" in r and "pathy.example/about" in r for r in reasons)
    assert any("missing required field(s): name" in r for r in reasons)
    assert any("source_url must be an http(s) URL: 'ftp://" in r for r in reasons)
    assert any("duplicate startup" in r for r in reasons)
    assert any("matches no loaded startup" in r for r in reasons)
    assert any("source_url must be an http(s) URL: 'not a url'" in r for r in reasons)
    assert any("duplicate founder" in r for r in reasons)
    assert counts(db) == (1, 1)
    assert all(s.line > 1 for s in report.skipped)  # line numbers point into the CSV


# ---------------------------------------------------------------- idempotency
def test_seeding_twice_is_idempotent(db, data_dir):
    load_all(db, data_dir)
    before = {(f.id, f.name, f.education, f.past_companies, f.enrichment_source_url) for f in db.scalars(select(Founder))}
    startup_ids = {s.id for s in db.scalars(select(Startup))}
    report = load_all(db, data_dir)
    after = {(f.id, f.name, f.education, f.past_companies, f.enrichment_source_url) for f in db.scalars(select(Founder))}
    assert before == after
    assert {s.id for s in db.scalars(select(Startup))} == startup_ids
    assert counts(db) == (2, 3)
    assert report.enriched == 2  # recomputed identically, not doubled


def test_reseed_replaces_changed_and_removed_rows(db, data_dir):
    load_all(db, data_dir)
    write_csv(data_dir / "startups.csv", STARTUP_COLUMNS, [startup("Acme Robotics", "acme.example", city="Mumbai")])
    write_csv(data_dir / "founders.csv", FOUNDER_COLUMNS, [founder("Acme Robotics", "Asha Rao")])
    report = load_all(db, data_dir)
    assert counts(db) == (1, 1)
    assert db.scalar(select(Startup.city)) == "Mumbai"
    assert (report.removed_startups, report.removed_founders) == (1, 2)


def test_reseed_keeps_founders_with_outreach_history(db, data_dir):
    load_all(db, data_dir)
    ravi = db.scalar(select(Founder).where(Founder.name == "Ravi Iyer"))
    db.add(Outreach(founder_id=ravi.id, email_subject="hi", email_body="hello"))
    db.commit()
    write_csv(data_dir / "founders.csv", FOUNDER_COLUMNS, [founder("Acme Robotics", "Asha Rao")])
    report = load_all(db, data_dir)
    assert db.get(Founder, ravi.id) is not None
    assert any("outreach history" in w for w in report.warnings)


# ---------------------------------------------------------------- GENERIC prefix
def test_generic_prefix_goes_to_startup_not_founder(db, data_dir):
    report = load_all(db, data_dir)
    ledgerly = db.scalar(select(Startup).where(Startup.name == "Ledgerly"))
    vikram = db.scalar(select(Founder).where(Founder.name == "Vikram Shah"))
    assert ledgerly.generic_email == "hello@ledgerly.example"
    assert vikram.email is None and vikram.email_status == "unknown"
    assert report.generic_emails == 1


def test_personal_public_email_on_company_page_is_verified(db, data_dir):
    write_csv(data_dir / "founders.csv", FOUNDER_COLUMNS, [
        founder("Acme Robotics", "Asha Rao", public_email="asha@acme.example",
                public_email_source_url="https://www.acme.example/team"),
        founder("Ledgerly", "Vikram Shah", public_email="vikram@ledgerly.example",
                public_email_source_url="https://news.example.org/interview"),
    ])
    load_all(db, data_dir)
    asha = db.scalar(select(Founder).where(Founder.name == "Asha Rao"))
    vikram = db.scalar(select(Founder).where(Founder.name == "Vikram Shah"))
    assert (asha.email_status, asha.email_evidence_url) == ("verified", "https://www.acme.example/team")
    assert vikram.email_status == "unknown" and vikram.email == "vikram@ledgerly.example"
    # Removing the public email from the CSV clears the seed-provided address on re-seed.
    write_csv(data_dir / "founders.csv", FOUNDER_COLUMNS, [founder("Acme Robotics", "Asha Rao")])
    load_all(db, data_dir)
    assert db.scalar(select(Founder.email).where(Founder.name == "Asha Rao")) is None


# ---------------------------------------------------------------- enrichment
def test_enrichment_fills_only_empty_fields(db, data_dir):
    report = load_all(db, data_dir)
    asha = db.scalar(select(Founder).where(Founder.name == "Asha Rao"))
    ravi = db.scalar(select(Founder).where(Founder.name == "Ravi Iyer"))
    assert asha.education == "IIT Bombay"  # never overwritten
    assert asha.past_companies == "Flipkart; GreyOrange"  # was empty -> filled
    assert asha.enrichment_source_url == "https://alumni.example.org/asha"
    # per-field provenance: only the filled column points at the enrichment page
    assert asha.enriched_fields == "past_companies"
    assert asha.field_source_url("past_companies") == "https://alumni.example.org/asha"
    assert asha.field_source_url("education") == asha.source_url
    assert ravi.education == "NIT Trichy"
    assert (report.enriched, report.enriched_unmatched, report.enriched_empty) == (2, 1, 1)
    assert "Ghost Person" in report.enriched_unmatched_rows[0]


def test_enrichment_with_data_but_no_source_is_skipped(db, data_dir):
    write_csv(data_dir / "founders_enriched.csv", ENRICHED_COLUMNS, [
        {"startup_name": "Acme Robotics", "name": "Ravi Iyer", "education": "Unsourced claim", "source_url": ""},
    ])
    report = load_all(db, data_dir)
    assert db.scalar(select(Founder.education).where(Founder.name == "Ravi Iyer")) is None
    assert report.skipped[0].reason == "has education/past_companies but no source_url"


# ---------------------------------------------------------------- source_kind
def test_source_kind_primary_vs_secondary(db, data_dir):
    load_all(db, data_dir)
    acme = db.scalar(select(Startup).where(Startup.name == "Acme Robotics"))
    ledgerly = db.scalar(select(Startup).where(Startup.name == "Ledgerly"))
    asha = db.scalar(select(Founder).where(Founder.name == "Asha Rao"))
    ravi = db.scalar(select(Founder).where(Founder.name == "Ravi Iyer"))
    assert StartupOut.model_validate(acme).source_kind == "primary"
    assert StartupOut.model_validate(ledgerly).source_kind == "secondary"
    assert FounderOut.model_validate(asha).source_kind == "primary"  # www. subdomain counts
    assert FounderOut.model_validate(ravi).source_kind == "secondary"


# ---------------------------------------------------------------- real CSVs
def test_real_data_files_load_cleanly(db):
    report = load_all(db, REPO_DATA)
    assert (report.startups_loaded, report.founders_loaded) == (25, 55)
    assert report.skipped == [] and report.enriched_unmatched == 0
    assert report.enriched == 6
    # data corrections: no education/past companies for Sarvam and Dubverse founders, no city for
    # Kombai and Dubverse, Rohit Taneja keeps past companies but has no education, Convin keeps education
    by_name = {f.name: f for f in db.scalars(select(Founder))}
    for name in ("Vivek Raghavan", "Pratyush Kumar", "Varshul Gupta", "Anuja Dhawan"):
        assert not by_name[name].education and not by_name[name].past_companies
    assert not by_name["Rohit Taneja"].education and by_name["Rohit Taneja"].past_companies == "Sony Japan; Mypoolin"
    for name in ("Ashish Santhalia", "Bharat Patidar", "Atul Shree"):
        assert by_name[name].education == "IIT Delhi" and not by_name[name].past_companies
    for domain in ("kombai.com", "dubverse.ai"):
        assert db.scalar(select(Startup).where(Startup.domain == domain)).city is None
    ishitva = db.scalar(select(Startup).where(Startup.domain == "ishitva.in"))
    assert ishitva.generic_email == "info@ishitva.in"
    assert all(f.email is None for f in ishitva.founders)


def test_api_includes_source_kind(client_with_data):
    client, founder_id = client_with_data
    body = client.get(f"/api/founders/{founder_id}").json()
    assert body["source_kind"] in ("primary", "secondary")
    assert body["startup"]["source_kind"] in ("primary", "secondary")
    assert "email_candidates" in body


@pytest.fixture
def client_with_data():
    from fastapi.testclient import TestClient

    from app.database import SessionLocal
    from app.main import app

    with TestClient(app) as client:
        with SessionLocal() as session:
            load_all(session, REPO_DATA)
            founder_id = session.scalar(select(Founder.id).where(Founder.name == "Vivek Raghavan"))
        yield client, founder_id


# ---------------------------------------------------------------- migration
def test_migration_relaxes_not_null_and_keeps_ids(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE startups (id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL, domain VARCHAR(200) NOT NULL,"
            " sector VARCHAR(120) NOT NULL, city VARCHAR(120) NOT NULL, stage VARCHAR(60) NOT NULL,"
            " description TEXT NOT NULL, source_url VARCHAR(500) NOT NULL)"
        )
        conn.exec_driver_sql(
            "INSERT INTO startups VALUES (7, 'Old Co', 'old.example', '', '', '', '', 'https://old.example')"
        )
    init_db(engine)
    init_db(engine)  # second run is a no-op
    cols = {c["name"]: c["nullable"] for c in inspect(engine).get_columns("startups")}
    assert cols["sector"] is True and cols["founded_year"] is True and cols["name"] is False
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, name FROM startups")).fetchall() == [(7, "Old Co")]
    engine.dispose()
