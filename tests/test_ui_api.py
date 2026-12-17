"""The local web app's API: read accounts and replies, approve, edit, mark meetings, start jobs."""
from datetime import datetime, timezone

import pytest
from starlette.testclient import TestClient

from bdagent.db import Store
from bdagent.models import Business, Contact, Event, Evidence, Message
from bdagent.outreach_text import OPT_OUT
from bdagent.settings import Settings
from bdagent.web.app import create_app

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


@pytest.fixture
def env(tmp_path):
    s = Settings(_env_file=None, db_path=str(tmp_path / "t.db"))
    st = Store(s.db_path)
    old = st.create_run("curiosity-investors-v1-superseded", "US")
    run = st.create_run("curiosity-buyers", "United States")
    st.upsert_business(Business(id="b1", run_id=run.id, name="Gimlet Labs", website="https://gimletlabs.ai",
                                city="US", rank=1, priority="High", status="verified", score=0.9,
                                signals=["funding: $300M Series B (2026-09-04) (1 source)"], sub_type="AI lab"))
    st.upsert_business(Business(id="b2", run_id=run.id, name="Other", city="US", status="needs_review",
                                reject_reason="no named decision-maker found"))
    st.add_evidence("b1", Evidence(field="signal:funding", value="$300M Series B", source_url="https://n.com/a",
                                   quote="Gimlet raised $300M", date="2026-09-04", verified=True))
    st.upsert_contact(Contact(id="c1", business_id="b1", role="primary", name="Zain Asgar", title="CEO",
                              role_key="economic"))
    st.add_message(Message(id="m0", contact_id="c1", business_id="b1", channel="email", step=0, subject="Hi",
                           body=f"Hello\n\n{OPT_OUT}"))
    st.add_message(Message(id="m3", contact_id="c1", business_id="b1", channel="email", step=3, subject="Re: Hi",
                           body="bump", sent_at=NOW))
    st.add_message(Message(id="r1", contact_id="c1", business_id="b1", channel="email", step=0, body="pick a time",
                           kind="reply"))
    st.add_event(Event(message_id="m0", business_id="b1", type="reply", at=NOW, payload={"text": "Yes, call?"}))
    st.add_event(Event(message_id="m0", business_id="b1", type="reply_sorted", at=NOW,
                       payload={"kind": "interested", "summary": "wants a call", "reply_message_id": "m0"}))
    brief = tmp_path / "output" / run.id / "briefs"
    brief.mkdir(parents=True)
    (brief / "01-gimlet-labs.md").write_text("# 1. Gimlet Labs\n\n## Why now\n\n- funding", encoding="utf-8")
    jobs = []
    app = create_app(s, out_dir=tmp_path / "output", launch=lambda args, log: jobs.append(args) or 4242)
    return TestClient(app), st, run, old, jobs


def test_page_and_lanes_show_only_current_lane_runs(env):
    client, st, run, old, _ = env
    assert client.get("/").status_code == 200 and "<html" in client.get("/").text.lower()
    lanes = client.get("/api/lanes").json()
    assert [(x["lane"], x["run_id"]) for x in lanes] == [("buyers", run.id)]
    assert lanes[0]["funnel"]["Accounts found"] == 2


def test_accounts_list_has_ranked_rows_with_status(env):
    client, _, run, _, _ = env
    rows = client.get(f"/api/runs/{run.id}/accounts").json()
    assert [r["name"] for r in rows] == ["Gimlet Labs"]
    r = rows[0]
    assert r["priority"] == "High" and r["why"][0].startswith("funding") and r["primary"] == "Zain Asgar, CEO"
    assert r["status"] == "replied"
    review = client.get(f"/api/runs/{run.id}/review").json()
    assert review == [{"name": "Other", "website": "", "reason": "no named decision-maker found"}]


def test_account_detail_has_brief_evidence_people_and_their_sequence(env):
    client, *_ = env
    a = client.get("/api/accounts/b1").json()
    assert a["brief"].startswith("# 1. Gimlet Labs")
    assert a["evidence"][0]["quote"] == "Gimlet raised $300M"
    steps = [(m["step"], m["kind"]) for m in a["people"][0]["messages"]]
    assert steps == [(0, "sequence"), (3, "sequence"), (0, "reply")]
    assert client.get("/api/accounts/nope").status_code == 404


def test_approve_and_unapprove_an_account_touch_only_unsent_sequence_steps(env):
    client, st, run, *_ = env
    assert client.post("/api/accounts/b1/approve", json={"approved": True}).json() == {"changed": 1}
    got = {m.id: m.approved for m in st.messages(run.id)}
    assert got == {"m0": True, "m3": False, "r1": False}
    client.post("/api/accounts/b1/approve", json={"approved": False})
    assert not next(m for m in st.messages(run.id) if m.id == "m0").approved


def test_editing_a_draft_keeps_the_opt_out_logs_it_and_refuses_sent_ones(env):
    client, st, run, *_ = env
    r = client.put("/api/messages/m0", json={"subject": "New", "body": "Rewritten by hand"})
    assert r.status_code == 200
    m = next(m for m in st.messages(run.id) if m.id == "m0")
    assert m.subject == "New" and m.body == f"Rewritten by hand\n\n{OPT_OUT}"
    assert any(e.type == "edited_by_hand" for e in st.events("b1"))
    assert client.put("/api/messages/m3", json={"body": "x"}).status_code == 409


def test_replies_list_and_approving_one_answer(env):
    client, st, run, *_ = env
    rows = client.get(f"/api/runs/{run.id}/replies").json()
    assert rows[0]["kind"] == "interested" and rows[0]["their_text"] == "Yes, call?"
    assert rows[0]["draft"]["id"] == "r1"
    client.post("/api/messages/r1/approve", json={"approved": True})
    assert next(m for m in st.messages(run.id) if m.id == "r1").approved
    assert client.post("/api/messages/m0/approve", json={"approved": True}).status_code == 400  # not a reply


def test_mark_booked_and_funnel(env):
    client, st, run, *_ = env
    assert client.post(f"/api/runs/{run.id}/booked", json={"account": "Gimlet Labs"}).status_code == 200
    assert client.post(f"/api/runs/{run.id}/booked", json={"account": "Nobody"}).status_code == 404
    f = client.get("/api/funnel").json()
    assert f["columns"][0] == "Lane" and f["rows"][0][0] == "buyers" and f["rows"][0][9] == "1"


def test_jobs_start_safe_commands_only(env, tmp_path):
    client, _, run, _, jobs = env
    r = client.post("/api/jobs", json={"action": "run", "lane": "partners", "target": 10})
    assert r.status_code == 200 and jobs[-1][:3] == ["accounts", "--lane", "partners"]
    assert "--target" in jobs[-1] and "10" in jobs[-1]
    client.post("/api/jobs", json={"action": "resume", "run_id": run.id})
    assert jobs[-1] == ["accounts", "--resume", run.id]
    client.post("/api/jobs", json={"action": "followup", "run_id": run.id})
    assert jobs[-1] == ["followup", "--run", run.id] and "--live" not in jobs[-1]
    assert client.post("/api/jobs", json={"action": "run", "lane": "rockets"}).status_code == 400
    assert client.post("/api/jobs", json={"action": "send-live"}).status_code == 400
    listed = client.get("/api/jobs").json()
    assert len(listed) == 3 and listed[0]["args"][0] in ("accounts", "followup")


def test_excel_download(env):
    client, *_ = env
    r = client.get("/api/excel")
    assert r.status_code == 200 and r.content[:2] == b"PK"
