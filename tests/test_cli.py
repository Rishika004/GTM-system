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


def test_accounts_command_rejects_unknown_lane_and_passes_options(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["accounts", "--lane", "shops"])
    assert r.exit_code == 1 and "buyers, investors or partners" in r.output
    import bdagent.accounts.pipeline as ap

    got = {}

    def fake(lane, target, settings, config, **kw):
        got.update(lane=lane, target=target, **kw)
        from bdagent.models import Run
        from datetime import datetime, timezone
        return Run(id="r1", industry="curiosity-buyers", city="United States", started_at=datetime.now(timezone.utc))

    monkeypatch.setattr(ap, "run_accounts", fake)
    r = CliRunner().invoke(app, ["accounts", "--lane", "buyers", "--target", "5", "--seeds", "s.csv"])
    assert r.exit_code == 0, r.output
    assert got["lane"] == "buyers" and got["target"] == 5 and got["seeds_path"] == "s.csv"


def test_sheet_command_needs_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["sheet", "--runs", "nope"])
    assert r.exit_code == 1 and "nope" in r.output
