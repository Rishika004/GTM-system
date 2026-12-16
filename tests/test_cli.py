from typer.testing import CliRunner

from bdagent.cli import app


def test_doctor_exits_zero(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["doctor"])
    assert r.exit_code == 0, r.output
    assert "Tier 0" in r.output


def test_stats_without_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["stats"])
    assert r.exit_code == 1 and "No runs yet" in r.output


def test_stats_says_cost_is_at_paid_rates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from bdagent.db import Store

    Store("bdagent.db").create_run("Repair", "Hyderabad")
    r = CliRunner().invoke(app, ["stats"])
    assert r.exit_code == 0, r.output
    assert "paid rates" in r.output and "free tier" in r.output.lower()
