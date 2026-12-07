import json
import re

from eval import run_eval


def test_profiles_are_synthetic():
    data = json.loads(run_eval.PROFILES.read_text(encoding="utf-8"))["profiles"]
    assert len(data) == 10
    for p in data:
        form = p["form"]
        assert form["email"].endswith("@example.com")
        for key in ("github_url", "linkedin_url"):
            if key in form:
                assert "-example" in form[key]
        assert p["expect"]["sectors"] or p["expect"]["cities"]


def test_eval_runs_and_writes_report(tmp_path, capsys):
    report = tmp_path / "eval_report.md"
    code = run_eval.main(["--emails-per-profile", "3", "--report", str(report)])
    text = report.read_text(encoding="utf-8")
    assert "| Emails with zero unsupported claims |" in text
    assert "## Per profile" in text
    assert code in (0, 1)
    out = capsys.readouterr().out
    assert "p01-ml-bengaluru" in out
    # the email checks hold for every profile; only the ranking check may legitimately miss
    for line in text.splitlines():
        if re.match(r"\| p\d\d-", line):
            cells = [c.strip() for c in line.strip("|").split("|")]
            unfaithful, cgpa_phone, duplicates, out_of_range = cells[4], cells[5], cells[6], cells[8]
            assert (unfaithful, cgpa_phone, duplicates, out_of_range) == ("0", "0", "0", "0"), line
