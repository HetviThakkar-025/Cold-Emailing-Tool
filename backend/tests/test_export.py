"""Exporting pipeline results and restoring them on a fresh database (first-start bootstrap)."""

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.bootstrap import bootstrap_if_empty
from app.database import init_db
from app.loader import load_all
from app.models import Founder, Startup
from pipeline import export

REPO_DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def make_db(tmp_path):
    engines = []

    def make(name: str) -> Session:
        engine = create_engine(f"sqlite:///{(tmp_path / name).as_posix()}")
        engines.append(engine)
        init_db(engine)
        return Session(engine)

    yield make
    for e in engines:
        e.dispose()


def _simulate_pipeline(db: Session) -> Founder:
    """Set results the way run_pipeline would, on the real seed data."""
    load_all(db, REPO_DATA)
    s = db.scalar(select(Startup).where(Startup.domain == "bolna.ai"))
    s.mx_ok, s.mx_provider, s.generic_email = True, "google", "hello@bolna.ai"
    f = s.founders[0]
    f.email, f.email_status, f.email_confidence = "maitreya@bolna.ai", "likely", 0.85
    f.email_method, f.email_evidence_url = "pattern first@ from team page", "https://www.bolna.ai/team"
    f.email_candidates_json = json.dumps([{"address": "maitreya@bolna.ai", "pattern": "first", "rank": 1,
                                           "confidence": 0.85, "is_guess": False, "smtp": None, "evidence": []}])
    db.commit()
    return f


def test_export_shape(make_db):
    db = make_db("a.db")
    _simulate_pipeline(db)
    data = export.export_results(db)
    assert data["format"] == 1 and data["exported_at"]
    assert len(data["startups"]) == 25 and len(data["founders"]) == 55
    assert data["startups"]["bolna.ai"] == {"mx_ok": True, "mx_provider": "google", "generic_email": "hello@bolna.ai"}
    entry = data["founders"][export.founder_key("bolna.ai", "Maitreya Wagh")]
    assert entry["email"] == "maitreya@bolna.ai" and entry["email_status"] == "likely"
    assert entry["email_evidence_url"] == "https://www.bolna.ai/team"
    assert entry["candidates"][0]["address"] == "maitreya@bolna.ai"
    # only public pipeline output: no profile or outreach data
    assert set(data) == {"format", "exported_at", "startups", "founders"}


def test_export_fills_missing_likely_evidence_url_from_stored_candidates(make_db):
    db = make_db("ev.db")
    f = _simulate_pipeline(db)
    f.email_evidence_url = None
    f.email_candidates_json = json.dumps([{"address": "maitreya@bolna.ai", "pattern": "first", "rank": 1,
                                           "confidence": 0.6, "is_guess": False, "smtp": None,
                                           "evidence": [{"address": "x@bolna.ai", "url": "https://www.bolna.ai/contact"}]}])
    db.commit()
    entry = export.export_results(db)["founders"][export.founder_key("bolna.ai", "Maitreya Wagh")]
    assert entry["email_evidence_url"] == "https://www.bolna.ai/contact"
    others = [v for k, v in export.export_results(db)["founders"].items() if v["email"] is None]
    assert all(v["email_evidence_url"] is None for v in others)


def test_apply_restores_results_on_fresh_db(make_db, tmp_path):
    src = make_db("src.db")
    _simulate_pipeline(src)
    path = export.write_results(src, tmp_path / "email_results.json")

    dst = make_db("dst.db")
    load_all(dst, REPO_DATA)
    report = export.apply_file(dst, path)
    dst.commit()
    assert report.startups_updated == 25 and report.founders_updated == 55
    assert report.unmatched == [] and report.skipped == []
    f = dst.scalar(select(Founder).where(Founder.name == "Maitreya Wagh"))
    assert (f.email, f.email_status, f.email_confidence) == ("maitreya@bolna.ai", "likely", 0.85)
    assert f.email_candidates[0]["rank"] == 1
    s = dst.scalar(select(Startup).where(Startup.domain == "bolna.ai"))
    assert (s.mx_ok, s.mx_provider, s.generic_email) == (True, "google", "hello@bolna.ai")
    # seed-provided generic inboxes survive a null in the export
    assert dst.scalar(select(Startup.generic_email).where(Startup.domain == "ishitva.in")) == "info@ishitva.in"


def test_apply_reports_unknown_and_invalid_rows(make_db):
    db = make_db("b.db")
    load_all(db, REPO_DATA)
    data = {
        "format": 1,
        "startups": {"gone.example": {"mx_ok": True}},
        "founders": {
            "gone.example|nobody": {"email_status": "verified"},
            export.founder_key("bolna.ai", "Maitreya Wagh"): {"email_status": "bogus", "email": "x@bolna.ai"},
            export.founder_key("bolna.ai", "Prateek Sachan"): {"email_status": "likely", "email": "not-an-email"},
        },
    }
    report = export.apply_results(db, data)
    assert report.unmatched == ["startup gone.example", "founder gone.example|nobody"]
    assert len(report.skipped) == 2 and report.founders_updated == 0
    with pytest.raises(ValueError):
        export.apply_results(db, {"format": 99})


def test_founder_key_is_case_and_space_insensitive():
    assert export.founder_key("Bolna.AI ", "Maitreya  Wagh") == export.founder_key("bolna.ai", "maitreya wagh")


def test_main_writes_file(make_db, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out.json"
    export.main(["--out", str(out)])
    assert json.loads(out.read_text(encoding="utf-8"))["format"] == 1
    assert "Exported" in capsys.readouterr().out


# ---------------------------------------------------------------- bootstrap
def _data_dir_with_results(tmp_path, make_db) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    for name in ("startups.csv", "founders.csv", "founders_enriched.csv"):
        (data_dir / name).write_bytes((REPO_DATA / name).read_bytes())
    src = make_db("src.db")
    _simulate_pipeline(src)
    export.write_results(src, data_dir / "email_results.json")
    return data_dir


def test_bootstrap_seeds_empty_db_and_applies_results(make_db, tmp_path):
    data_dir = _data_dir_with_results(tmp_path, make_db)
    db = make_db("fresh.db")
    assert bootstrap_if_empty(db, data_dir) is True
    assert db.scalar(select(func.count(Startup.id))) == 25
    assert db.scalar(select(Founder.email).where(Founder.name == "Maitreya Wagh")) == "maitreya@bolna.ai"
    # second start: data already there, nothing happens
    assert bootstrap_if_empty(db, data_dir) is False


def test_bootstrap_without_results_file_still_loads_csvs(make_db, tmp_path):
    data_dir = _data_dir_with_results(tmp_path, make_db)
    (data_dir / "email_results.json").unlink()
    db = make_db("fresh2.db")
    assert bootstrap_if_empty(db, data_dir) is True
    assert db.scalar(select(func.count(Founder.id))) == 55


def test_bootstrap_with_no_data_is_harmless(make_db, tmp_path):
    db = make_db("empty.db")
    assert bootstrap_if_empty(db, tmp_path / "missing") is False
    assert db.scalar(select(func.count(Startup.id))) == 0


def test_bootstrap_survives_a_broken_results_file(make_db, tmp_path):
    data_dir = _data_dir_with_results(tmp_path, make_db)
    (data_dir / "email_results.json").write_text("{not json", encoding="utf-8")
    db = make_db("broken.db")
    assert bootstrap_if_empty(db, data_dir) is True  # CSVs still load
    assert db.scalar(select(func.count(Startup.id))) == 25
    assert db.scalar(select(Founder.email).where(Founder.name == "Maitreya Wagh")) is None


def test_bootstrap_survives_results_with_wrong_format(make_db, tmp_path):
    data_dir = _data_dir_with_results(tmp_path, make_db)
    (data_dir / "email_results.json").write_text('{"format": 99}', encoding="utf-8")
    db = make_db("wrongformat.db")
    assert bootstrap_if_empty(db, data_dir) is True
    assert db.scalar(select(func.count(Founder.id))) == 55


def test_app_runs_without_env_and_test_send_reports_smtp_not_configured():
    import uuid

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, headers={"X-Session-Id": str(uuid.uuid4())}) as c:
        assert c.get("/api/health").json() == {"status": "ok"}
        r = c.post("/api/emails/test-send", json={"outreach_id": 1})
        assert r.status_code == 503 and "SMTP not configured" in r.json()["detail"]


def test_export_never_writes_personal_addresses_found_on_pages(make_db):
    db = make_db("redact.db")
    f = _simulate_pipeline(db)
    f.email_candidates_json = json.dumps([
        {"address": "maitreya.wagh@bolna.ai", "pattern": "first.last", "rank": 1, "confidence": 0.6, "is_guess": False,
         "smtp": None, "evidence": [{"address": "priya.nair@bolna.ai", "url": "https://www.bolna.ai/privacy"},
                                    {"address": "ravi.iyer@bolna.ai", "url": "https://www.bolna.ai/privacy"},
                                    {"address": "asha.rao@bolna.ai", "url": "https://www.bolna.ai/team"}]},
        {"address": "maitreya@bolna.ai", "pattern": "first", "rank": 2, "confidence": 0.05, "is_guess": False,
         "smtp": None, "evidence": []},
    ])
    db.commit()
    data = export.export_results(db)
    text = json.dumps(data)
    for seen in ("priya.nair@", "ravi.iyer@", "asha.rao@"):
        assert seen not in text
    entry = data["founders"][export.founder_key("bolna.ai", "Maitreya Wagh")]
    top, second = entry["candidates"]
    assert top["address"] == "maitreya.wagh@bolna.ai"  # guessed candidates are kept
    assert top["evidence"] == [
        {"pattern": "first.last", "url": "https://www.bolna.ai/privacy", "count": 2},
        {"pattern": "first.last", "url": "https://www.bolna.ai/team", "count": 1},
    ]
    assert second["address"] == "maitreya@bolna.ai" and second["evidence"] == []
    assert data["startups"]["bolna.ai"]["generic_email"] == "hello@bolna.ai"  # generic inbox kept
    # re-exporting an already-redacted file keeps the counts
    assert export.redact_evidence(top) == top
