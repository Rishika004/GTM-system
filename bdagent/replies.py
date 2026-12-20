"""What happens after someone writes back: sort the reply, draft an answer, and notice the booked meeting.

Kinds: interested (answer + booking link), question (answer it from the facts), referral (thank, ask for the
intro), not_now (ask when to check back), not_interested (suppress, no answer), out_of_office (the sequence
carries on). Answers are drafts: a person approves each one before it is sent.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel

from .accounts.draft import speaks_as_staff, unsupported_claims
from .lanes import load_client
from .db import new_id
from .models import Event, Message

Kind = Literal["interested", "question", "referral", "not_now", "not_interested", "out_of_office"]
ANSWERED = ("interested", "question", "referral", "not_now")
BOOKING_PLACEHOLDER = "[BOOKING LINK]"

SORT_SYSTEM = """You sort a reply to a cold business email. Choose one kind:
interested (wants a call or details), question (asks something before deciding), referral (points to someone
else), not_now (maybe later), not_interested (no, or asks to stop), out_of_office (an automatic away message).
summary: one short sentence on what they said."""

def answer_prompt(sender: str, name: str, short: str) -> str:
    return ANSWER_SYSTEM.format(sender=sender, name=name, short=short)


ANSWER_SYSTEM = """You write a short answer from {sender}, a business-development associate writing as herself
about {name} (always "{name}" or "they", never "we" or "our"). At most 80 words, plain text, start
with "Hi <first name>,", sign with the sender's first name. Use ONLY the facts given; if they ask something the
facts do not answer, say she will find out. No links (a booking link is added for you when needed).
- interested: thank them and suggest they pick a time.
- question: answer from the facts.
- referral: thank them and ask if they could introduce her to that person.
- not_now: thank them and ask when would be a better time to check back."""


class ReplySort(BaseModel):
    kind: Kind
    summary: str


class ReplyDraft(BaseModel):
    body: str


def _sorted_ids(events) -> set[str | None]:
    return {e.payload.get("reply_message_id") for e in events if e.type == "reply_sorted"}


def sort_replies(run, store, settings, llm, *, now: datetime | None = None) -> dict[str, int]:
    from .lanes import load_allowed_facts

    now = now or datetime.now(timezone.utc)
    allowed = load_allowed_facts()
    counts: dict[str, int] = {}
    msgs = {m.id: m for m in store.messages(run.id)}
    for b in store.businesses(run.id):
        events = store.events(b.id)
        done = _sorted_ids(events)
        for e in (e for e in events if e.type == "reply" and e.message_id not in done):
            text = (e.payload.get("text") or "").strip()
            original = msgs.get(e.message_id)
            if not text or original is None:
                continue  # no text to read (an older reply): a person handles it
            s = llm.json(SORT_SYSTEM, text, ReplySort)
            store.add_event(Event(message_id=e.message_id, business_id=b.id, type="reply_sorted", at=now,
                                  payload={"kind": s.kind, "summary": s.summary, "reply_message_id": e.message_id}))
            counts[s.kind] = counts.get(s.kind, 0) + 1
            if s.kind == "not_interested":
                for addr in (original.real_recipient, original.actual_recipient if original.live else None):
                    if addr and addr != "(no address found)":
                        store.suppress(addr, "replied: not interested")
            if s.kind in ANSWERED:
                _answer(b, original, text, s.kind, store, settings, llm, allowed, now)
    return counts


def _answer(b, original: Message, their_text: str, kind: str, store, settings, llm, allowed, now) -> None:
    org = load_client()
    contact = next((c for c in store.contacts(b.id) if c.id == original.contact_id), None)
    facts = store.evidence(b.id)
    checked = [f"- {f.value} (\"{f.quote}\")" for f in facts if f.verified and f.field != "person"]
    prompt = (f"Kind: {kind}\nRecipient: {contact.name if contact else ''} at {b.name}\nTheir reply:\n{their_text}\n"
              f"Checked facts about {b.name}:\n" + ("\n".join(checked) or "- (none)") +
              f"\nFacts about {org.name} you may use:\n" + "\n".join(f"- {a}" for a in allowed))
    system = answer_prompt(settings.sender_name, org.name, org.short_name)
    ok = [*allowed, b.name, settings.sender_name, their_text, *(c.name for c in store.contacts(b.id))]

    def problems(d: ReplyDraft) -> list[str]:
        out = unsupported_claims(d.body, facts, ok)
        if speaks_as_staff(d.body, org.short_name):
            out.append(f"speaks as {org.short_name} staff")
        return out

    d = llm.json(system, prompt, ReplyDraft)
    issues = problems(d)
    if issues:
        d = llm.json(system, prompt + "\n\nYour last draft had these problems; remove them: " + "; ".join(issues),
                     ReplyDraft)
        issues = problems(d)
    if issues:
        store.add_event(Event(message_id=original.id, business_id=b.id, type="reply_draft_dropped", at=now,
                              payload={"claims": issues}))
        return
    body = d.body.strip()
    if kind == "interested":
        body += f"\n\nYou can pick a time that suits you here: {settings.booking_url or BOOKING_PLACEHOLDER}"
    email = original.channel == "email"
    subject = original.subject or ""
    store.add_message(Message(id=new_id(), contact_id=original.contact_id, business_id=b.id,
                              channel="email" if email else "linkedin_dm", step=0, kind="reply", body=body,
                              subject=(subject if subject.lower().startswith("re:") else f"Re: {subject}")
                              if email else None, thread_id=original.thread_id))


def detect_meetings(run, store, senders: dict, *, now: datetime | None = None) -> int:
    """Count a meeting when a calendar email (invite or booking confirmation) names someone who replied."""
    sender = senders.get("email")
    if sender is None or not hasattr(sender, "meeting_with"):
        return 0
    now = now or datetime.now(timezone.utc)
    found = 0
    for b in store.businesses(run.id):
        events = store.events(b.id)
        replies = [e for e in events if e.type == "reply_sorted" and e.payload.get("kind") in ANSWERED]
        if not replies or any(e.type == "meeting_booked" for e in events):
            continue
        after = min(e.at for e in replies)
        addrs = []
        for m in store.business_messages(b.id):
            if m.channel == "email" and m.sent_at:
                addrs += [a for a in (m.actual_recipient, m.real_recipient) if a and "@" in a]
        for addr in dict.fromkeys(addrs):
            if sender.meeting_with(addr, after):
                store.add_event(Event(business_id=b.id, type="meeting_booked", at=now,
                                      payload={"address": addr, "how": "calendar email"}))
                found += 1
                break
    return found


def mark_booked(run, store, account: str, *, now: datetime | None = None) -> str | None:
    """For meetings booked another way (LinkedIn, a phone call): mark the account by name."""
    want = account.strip().lower()
    b = next((b for b in store.businesses(run.id) if b.name.lower() == want), None)
    if b is None:
        return None
    store.add_event(Event(business_id=b.id, type="meeting_booked", at=now or datetime.now(timezone.utc),
                          payload={"how": "marked by hand"}))
    return b.name
