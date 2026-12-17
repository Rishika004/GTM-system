"""Gap 2: replies are sorted, answered with a draft (booking link for "interested"), and meetings are detected."""
from datetime import datetime, timedelta, timezone

from bdagent.followup import run_followup, should_stop
from bdagent.models import Business, Contact, Event, Evidence, Message
from bdagent.replies import BOOKING_PLACEHOLDER, ReplyDraft, ReplySort, detect_meetings, mark_booked, sort_replies
from bdagent.send.gmail import plain_reply
from bdagent.settings import Config, Settings

NOW = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
S = Settings(_env_file=None, sender_name="Rishika Thakur", booking_url="https://cal.com/rishika/20min",
             test_email="me@test.com", test_linkedin_url="https://www.linkedin.com/in/me-test")


def _setup(store, *, reply_text="Sounds interesting, happy to talk next week."):
    run = store.create_run("curiosity-buyers", "United States")
    store.upsert_business(Business(id="b", run_id=run.id, name="Together AI", city="US", rank=1))
    store.add_evidence("b", Evidence(field="signal:funding", value="$305M Series B", source_url="https://n.com",
                                     quote="Together AI raised $305 million", verified=True))
    store.upsert_contact(Contact(id="c", business_id="b", role="primary", name="Vipul Ved Prakash", title="CEO",
                                 email="vipul@together.ai", email_status="found"))
    store.add_message(Message(id="e0", contact_id="c", business_id="b", channel="email", step=0, subject="Capacity",
                              body="Hi Vipul", approved=True, sent_at=NOW - timedelta(days=1), thread_id="t1",
                              real_recipient="vipul@together.ai", actual_recipient="me@test.com", live=False))
    store.add_message(Message(id="e3", contact_id="c", business_id="b", channel="email", step=3, subject="Re: Capacity",
                              body="bump", approved=True))
    store.add_event(Event(message_id="e0", business_id="b", type="reply", at=NOW,
                          payload={"channel": "email", "text": reply_text}))
    return run


def _llm(fake_llm, kind, body="Hi Vipul, thanks for the reply. Rishika"):
    return fake_llm({"ReplySort": ReplySort(kind=kind, summary="wants a call"), "ReplyDraft": ReplyDraft(body=body)})


def test_interested_reply_gets_a_draft_with_the_booking_link_in_the_same_thread(store, fake_llm):
    run = _setup(store)
    out = sort_replies(run, store, S, _llm(fake_llm, "interested"), now=NOW)
    assert out == {"interested": 1}
    reply = next(m for m in store.messages(run.id) if m.kind == "reply")
    assert reply.thread_id == "t1" and reply.channel == "email" and not reply.approved
    assert reply.subject == "Re: Capacity" and "https://cal.com/rishika/20min" in reply.body
    sorted_ev = [e for e in store.events("b") if e.type == "reply_sorted"]
    assert sorted_ev[0].payload["kind"] == "interested"
    assert sort_replies(run, store, S, _llm(fake_llm, "interested"), now=NOW) == {}  # sorted once only


def test_not_interested_suppresses_and_drafts_nothing(store, fake_llm):
    run = _setup(store, reply_text="Not for us, please remove me.")
    sort_replies(run, store, S, _llm(fake_llm, "not_interested"), now=NOW)
    assert not any(m.kind == "reply" for m in store.messages(run.id))
    assert store.is_suppressed("vipul@together.ai")


def test_out_of_office_does_not_stop_the_sequence(store, fake_llm):
    run = _setup(store, reply_text="I'm out of office until 5 January.")
    sort_replies(run, store, S, _llm(fake_llm, "out_of_office"), now=NOW)
    assert should_stop(store.events("b")) is None
    assert not any(m.kind == "reply" for m in store.messages(run.id))


def test_no_booking_link_leaves_a_placeholder_that_never_sends(store, fake_llm):
    from bdagent.send import send_due

    run = _setup(store)
    s = S.model_copy(update={"booking_url": None})
    sort_replies(run, store, s, _llm(fake_llm, "interested"), now=NOW)
    reply = next(m for m in store.messages(run.id) if m.kind == "reply")
    assert BOOKING_PLACEHOLDER in reply.body
    reply.approved = True
    store.update_message(reply)

    class Email:
        sent = []

        def send(self, *a, **k):
            self.sent.append(a)
            return "x", "t1"

    e = Email()
    send_due(run, store, s, Config(), live=False, now=NOW, senders={"email": e}, sleep=lambda x: None)
    assert e.sent == [] and any(ev.type == "needs_booking_link" for ev in store.events("b"))


def test_reply_with_invented_claims_is_dropped(store, fake_llm):
    run = _setup(store)
    sort_replies(run, store, S, _llm(fake_llm, "question", body="We charge $1.20 per GPU-hour."), now=NOW)
    assert not any(m.kind == "reply" for m in store.messages(run.id))
    assert any(e.type == "reply_draft_dropped" for e in store.events("b"))


def test_meeting_is_detected_once_from_a_calendar_email(store, fake_llm):
    run = _setup(store)
    sort_replies(run, store, S, _llm(fake_llm, "interested"), now=NOW)

    class Email:
        asked = []

        def meeting_with(self, address, after):
            self.asked.append(address)
            return address == "me@test.com"

    e = Email()
    assert detect_meetings(run, store, {"email": e}, now=NOW) == 1
    assert detect_meetings(run, store, {"email": e}, now=NOW) == 0
    assert [x.type for x in store.events("b")].count("meeting_booked") == 1


def test_mark_booked_by_hand(store):
    run = _setup(store)
    assert mark_booked(run, store, "together ai", now=NOW) == "Together AI"
    assert any(e.type == "meeting_booked" and e.payload["how"] == "marked by hand" for e in store.events("b"))


def test_followup_keeps_reply_drafts_and_records_the_reply_text(store, fake_llm):
    run = _setup(store)
    store.add_message(Message(id="r", contact_id="c", business_id="b", channel="email", step=0, body="answer",
                              kind="reply", thread_id="t1"))

    class Email:
        def reply_text(self, thread_id, after):
            return "Yes please"

        def send(self, to, subject, body, thread_id=None):
            return "x", thread_id

        def bounced(self, t):
            return False

    run_followup(store, S, Config(), live=False, now=NOW, senders={"email": Email()}, run=run, sleep=lambda x: None)
    msgs = {m.id: m for m in store.messages(run.id)}
    assert msgs["e3"].cancelled and not msgs["r"].cancelled


def test_reply_text_is_stored_when_the_sender_can_read_it(store):
    from bdagent.followup import _check_replies

    run = _setup(store)
    store.add_message(Message(id="e9", contact_id="c", business_id="b", channel="email", step=0, body="x",
                              sent_at=NOW, thread_id="t9", approved=True))

    class Email:
        def reply_text(self, thread_id, after):
            return "Tell me more" if thread_id == "t9" else None

        def bounced(self, t):
            return False

    _check_replies(run, store, {"email": Email()}, NOW, print)
    ev = [e for e in store.events("b") if e.type == "reply" and e.message_id == "e9"]
    assert ev and ev[0].payload["text"] == "Tell me more"


def test_plain_reply_drops_the_quoted_thread():
    text = "Sounds good, Tuesday works.\n\nOn Mon, 15 Dec 2026, Rishika wrote:\n> Hi Vipul\n> ..."
    assert plain_reply(text) == "Sounds good, Tuesday works."
