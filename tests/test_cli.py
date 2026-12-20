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


def test_approve_command_approves_ticked_rows_from_the_csv(tmp_path, monkeypatch):
    import csv

    from bdagent.db import Store
    from bdagent.models import Business, Message
    from bdagent.sheet import ACCOUNT_COLUMNS

    monkeypatch.chdir(tmp_path)
    st = Store("bdagent.db")
    run = st.create_run("curiosity-buyers", "US")
    st.upsert_business(Business(id="b1", run_id=run.id, name="A", city="US", rank=1))
    st.add_message(Message(id="m1", contact_id="c", business_id="b1", channel="email", step=0, body="x"))
    with open("accounts.csv", "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([ACCOUNT_COLUMNS, ["1", "A"] + [""] * 10 + ["yes", ""]])
    r = CliRunner().invoke(app, ["approve", "--run", run.id, "--file", "accounts.csv"])
    assert r.exit_code == 0, r.output
    assert "1 account" in r.output and "nothing was sent" in r.output.lower()
    assert Store("bdagent.db").messages(run.id)[0].approved


def test_booked_replies_and_approve_reply_commands(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from bdagent.db import Store
    from bdagent.models import Business, Event, Message

    monkeypatch.chdir(tmp_path)
    st = Store("bdagent.db")
    run = st.create_run("curiosity-buyers", "US")
    st.upsert_business(Business(id="b1", run_id=run.id, name="Gimlet Labs", city="US", rank=1))
    st.add_event(Event(message_id="m0", business_id="b1", type="reply_sorted", at=datetime.now(timezone.utc),
                       payload={"kind": "interested", "summary": "wants a call", "reply_message_id": "m0"}))
    st.add_message(Message(id="r1", contact_id="c", business_id="b1", channel="email", step=0, body="Hi, pick a time",
                           kind="reply"))
    r = CliRunner().invoke(app, ["replies", "--run", run.id])
    assert r.exit_code == 0 and "interested" in r.output and "r1" in r.output, r.output
    r = CliRunner().invoke(app, ["approve", "--run", run.id, "--reply", "r1"])
    assert r.exit_code == 0 and Store("bdagent.db").messages(run.id)[0].approved, r.output
    r = CliRunner().invoke(app, ["booked", "--run", run.id, "--account", "gimlet labs"])
    assert r.exit_code == 0 and "Gimlet Labs" in r.output, r.output
    r = CliRunner().invoke(app, ["booked", "--run", run.id, "--account", "Nobody"])
    assert r.exit_code == 1


def test_excel_command_writes_every_lane_and_the_funnel(tmp_path, monkeypatch):
    from openpyxl import load_workbook

    from bdagent.db import Store

    monkeypatch.chdir(tmp_path)
    st = Store("bdagent.db")
    a, b = st.create_run("curiosity-buyers", "US"), st.create_run("curiosity-partners", "India")
    r = CliRunner().invoke(app, ["excel", "--runs", f"{a.id},{b.id}", "--out", "out/demo.xlsx"])
    assert r.exit_code == 0, r.output
    assert load_workbook("out/demo.xlsx").sheetnames[:3] == ["Buyers", "Partners", "Funnel"]


def test_instantly_command_writes_the_import_file(tmp_path, monkeypatch):
    from bdagent.db import Store

    monkeypatch.chdir(tmp_path)
    run = Store("bdagent.db").create_run("curiosity-buyers", "US")
    r = CliRunner().invoke(app, ["instantly", "--run", run.id, "--out", "out"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "out" / "instantly-leads.csv").exists() and "0 lead" in r.output


def test_accounts_command_runs_a_saved_search_file(tmp_path, monkeypatch):
    import json

    import bdagent.accounts.pipeline as ap

    monkeypatch.chdir(tmp_path)
    got = {}

    def fake(lane, target, settings, config, **kw):
        got.update(lane=lane, target=target, **kw)
        from datetime import datetime, timezone

        from bdagent.models import Run
        return Run(id="r1", industry="gtm-buyers", city="India", started_at=datetime.now(timezone.utc))

    monkeypatch.setattr(ap, "run_accounts", fake)
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"lane": "buyers", "region": "India", "account_types": ["neocloud"],
                             "signals": ["funding"], "roles": ["economic"], "target": 5}))
    r = CliRunner().invoke(app, ["accounts", "--search", str(f)])
    assert r.exit_code == 0, r.output
    assert got["lane"] == "buyers" and got["target"] == 5 and got["search"].region == "India"
    f.write_text(json.dumps({"lane": "buyers", "region": "Mars"}))
    r = CliRunner().invoke(app, ["accounts", "--search", str(f)])
    assert r.exit_code == 1 and "United States or India" in r.output


def test_ui_command_needs_a_password(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("UI_PASSWORD", raising=False)
    r = CliRunner().invoke(app, ["ui"])
    assert r.exit_code == 1 and "UI_PASSWORD" in r.output
