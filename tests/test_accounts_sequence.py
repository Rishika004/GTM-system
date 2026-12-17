"""Gap 1: every drafted person gets the full 4-step sequence, and only accounts you ticked can send."""
import csv

from bdagent.accounts.sequence import FollowUps, approve_accounts, checked_ranks, draft_all_sequences, draft_sequence
from bdagent.lanes import load_allowed_facts, load_lane
from bdagent.models import Business, Contact, Evidence, Message
from bdagent.outreach_text import OPT_OUT
from bdagent.settings import Settings

BUYERS = load_lane("buyers")
ALLOWED = load_allowed_facts()
FACTS = [Evidence(field="signal:funding", value="$305M Series B", source_url="https://n.com/a",
                  quote="Together AI raised $305 million", date="2026-12-13", verified=True)]
B = Business(id="b1", run_id="r", name="Together AI", website="https://together.ai", city="United States", rank=1,
             stage_done=["draft"])
CEO = Contact(id="c1", business_id="b1", role="primary", name="Vipul Ved Prakash", title="CEO", role_key="economic",
              linkedin_url="https://www.linkedin.com/in/vipul")
S = Settings(_env_file=None, sender_name="Rishika Thakur")
FIRST = Message(id="m0", contact_id="c1", business_id="b1", channel="email", step=0,
                subject="Dedicated capacity for Together AI", body="Hi Vipul, ...")

GOOD = FollowUps(bump="Hi Vipul, a quick nudge on my note about dedicated B300 capacity from Q1 2027. Rishika",
                 linkedin_dm="Hi Vipul, thanks for connecting. Curiosity AI has dedicated B300 capacity from Q1 2027. "
                             "Open to a short call?",
                 final="Hi Vipul, last note from me. If dedicated capacity on 3 to 5 year terms is ever useful, "
                       "happy to share details. Rishika")
BAD = FollowUps(bump="We can do $1.50 per GPU-hour.", linkedin_dm="Our team serves OpenAI.", final="We are cheaper.")


def test_sequence_has_bump_dm_and_final_on_the_right_days():
    from bdagent.accounts.sequence import FOLLOWUP_STEPS

    assert FOLLOWUP_STEPS == (("email", 3), ("linkedin_dm", 6), ("email", 10))


def test_good_followups_become_three_unapproved_steps(store, fake_llm):
    msgs = draft_sequence(B, FACTS, CEO, FIRST, BUYERS, ALLOWED, S, fake_llm({"FollowUps": GOOD}), store=store)
    assert [(m.channel, m.step) for m in msgs] == [("email", 3), ("linkedin_dm", 6), ("email", 10)]
    assert all(not m.approved and m.contact_id == "c1" and m.kind == "sequence" for m in msgs)
    assert msgs[0].subject == "Re: Dedicated capacity for Together AI" and msgs[0].body.endswith(OPT_OUT)
    assert msgs[2].body.endswith(OPT_OUT) and not msgs[1].body.endswith(OPT_OUT)


def test_followups_with_claims_are_redrafted_then_dropped(store, fake_llm):
    llm = fake_llm({"FollowUps": BAD})
    assert draft_sequence(B, FACTS, CEO, FIRST, BUYERS, ALLOWED, S, llm, store=store) == []
    assert len(llm.calls) == 2
    assert any(e.type == "followups_dropped" for e in store.events("b1"))


def test_draft_all_sequences_only_for_people_with_a_first_email_and_resumes(store, fake_llm):
    run = store.create_run("curiosity-buyers", "United States")
    store.upsert_business(B.model_copy(update={"run_id": run.id}))
    store.upsert_contact(CEO)
    store.upsert_contact(Contact(id="c2", business_id="b1", role="backup", name="No Draft", role_key="technical"))
    store.add_message(FIRST)
    llm = fake_llm({"FollowUps": GOOD})
    draft_all_sequences(run, BUYERS, store, S, llm, workers=1)
    steps = [(m.contact_id, m.step) for m in store.messages(run.id)]
    assert steps.count(("c1", 3)) == 1 and ("c2", 3) not in steps
    draft_all_sequences(run, BUYERS, store, S, llm, workers=1)  # a resume does not draft twice
    assert len(llm.calls) == 1


def test_checked_ranks_reads_csv_and_xlsx(tmp_path):
    from openpyxl import Workbook

    from bdagent.sheet import ACCOUNT_COLUMNS

    rows = [["1", "A"] + [""] * 10 + ["Yes", ""], ["2", "B"] + [""] * 10 + ["no", ""],
            ["3", "C"] + [""] * 10 + ["y", ""]]
    p = tmp_path / "accounts.csv"
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([ACCOUNT_COLUMNS, *rows])
    assert checked_ranks(p) == {1, 3}
    wb = Workbook()
    ws = wb.active
    ws.title = "Buyers"
    for r in [ACCOUNT_COLUMNS, *rows]:
        ws.append(r)
    wb.save(tmp_path / "demo.xlsx")
    assert checked_ranks(tmp_path / "demo.xlsx", tab="Buyers") == {1, 3}


def test_approve_only_ticked_accounts_and_never_replies(store):
    run = store.create_run("curiosity-buyers", "United States")
    for i, name in ((1, "A"), (2, "B")):
        store.upsert_business(Business(id=f"b{i}", run_id=run.id, name=name, city="US", rank=i))
        store.add_message(Message(id=f"m{i}", contact_id="c", business_id=f"b{i}", channel="email", step=0, body="x"))
    store.add_message(Message(id="r1", contact_id="c", business_id="b1", channel="email", step=0, body="reply",
                              kind="reply"))
    assert approve_accounts(run, store, {1}) == 1
    got = {m.id: m.approved for m in store.messages(run.id)}
    assert got == {"m1": True, "m2": False, "r1": False}


def test_followup_email_stays_in_its_own_persons_thread(store, settings_with_tests):
    from datetime import datetime, timedelta, timezone

    from bdagent.send import send_due
    from bdagent.settings import Config

    now = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
    run = store.create_run("curiosity-buyers", "US")
    store.upsert_business(Business(id="b", run_id=run.id, name="A", city="US", rank=1))
    for cid in ("c1", "c2"):
        store.upsert_contact(Contact(id=cid, business_id="b", role="primary", name=cid))
        store.add_message(Message(id=f"{cid}-0", contact_id=cid, business_id="b", channel="email", step=0, body="x",
                                  approved=True, sent_at=now - timedelta(days=4), thread_id=f"thread-{cid}", live=False))
    store.add_message(Message(id="c2-3", contact_id="c2", business_id="b", channel="email", step=3, body="bump",
                              subject="Re: x", approved=True))

    class Email:
        threads = []

        def send(self, to, subject, body, thread_id=None):
            self.threads.append(thread_id)
            return "id", thread_id or "new"

    e = Email()
    send_due(run, store, settings_with_tests, Config(), live=False, now=now, senders={"email": e}, sleep=lambda s: None)
    assert e.threads == ["thread-c2"]
