"""Gap 3: the funnel from found accounts to booked meetings, per lane, in stats, CSV and the Excel file."""
from datetime import datetime, timezone

from bdagent.funnel import FUNNEL_COLUMNS, funnel, funnel_rows
from bdagent.models import Business, Event, Message

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def _run(store):
    run = store.create_run("curiosity-buyers", "US")
    specs = [("b1", "verified", 1), ("b2", "verified", 2), ("b3", "needs_review", None), ("b4", "rejected", None)]
    for bid, status, rank in specs:
        store.upsert_business(Business(id=bid, run_id=run.id, name=bid, city="US", status=status, rank=rank))
    for bid, approved, sent in (("b1", True, NOW), ("b2", False, None)):
        store.add_message(Message(id=f"{bid}-0", contact_id="c", business_id=bid, channel="email", step=0, body="x",
                                  approved=approved, sent_at=sent))
    store.add_message(Message(id="b1-r", contact_id="c", business_id="b1", channel="email", step=0, body="x",
                              kind="reply"))
    for t, payload in (("reply", {}), ("reply_sorted", {"kind": "interested"}), ("meeting_booked", {})):
        store.add_event(Event(message_id="b1-0", business_id="b1", type=t, payload=payload, at=NOW))
    return run


def test_funnel_counts_accounts_at_each_stage(store):
    f = funnel(_run(store), store)
    assert f == {"Accounts found": 4, "Passed every check": 2, "Ranked": 2, "Drafted": 2, "Approved": 1,
                 "Contacted": 1, "Replied": 1, "Interested": 1, "Meetings booked": 1}


def test_funnel_rows_add_lane_and_rates(store):
    rows = funnel_rows([_run(store)], store)
    assert FUNNEL_COLUMNS[0] == "Lane" and FUNNEL_COLUMNS[-2:] == ["Reply rate", "Meeting rate"]
    assert rows[0][0] == "buyers" and rows[0][-2:] == ["100%", "100%"]


def test_rates_are_dashes_before_anything_is_sent(store):
    run = store.create_run("curiosity-partners", "India")
    assert funnel_rows([run], store)[0][-2:] == ["-", "-"]


def test_funnel_is_a_tab_in_the_csv_folder_and_excel(store, tmp_path):
    from openpyxl import load_workbook

    from bdagent.sheet import write_accounts_csv, write_accounts_xlsx

    run = _run(store)
    write_accounts_csv(run, store, tmp_path)
    assert (tmp_path / run.id / "funnel.csv").exists()
    path = write_accounts_xlsx([run], store, tmp_path / "demo.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames[:2] == ["Buyers", "Funnel"]
    assert wb["Funnel"]["A2"].value == "buyers"


def test_stats_include_the_funnel_for_account_runs(store):
    from bdagent.stats import compute_stats

    run = _run(store)
    st = compute_stats(store.get_run(run.id), store, None)
    assert st["funnel"]["Meetings booked"] == 1
