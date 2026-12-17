"""`bdagent followup`: check for replies, stop sequences that should stop, send what is due.

Schedule (config followup_days): day 0 email + LinkedIn invite,
day 3 email bump, day 6 LinkedIn DM, day 10 last email. Any reply, bounce or opt-out stops a business.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from .models import Event
from .safety import LiveSendRefused
from .send import _aware, default_senders, send_due

MAX_CALLS_PER_PASS = 3
STOP_TYPES = ("reply", "bounce", "optout", "linkedin_declined", "callflow_goal", "callflow_not_interested")


def should_stop(events: list[Event]) -> str | None:
    away = {e.payload.get("reply_message_id") for e in events
            if e.type == "reply_sorted" and e.payload.get("kind") == "out_of_office"}
    for e in events:
        if e.type == "reply" and e.message_id in away:
            continue  # an away message: the sequence carries on
        if e.type in STOP_TYPES:
            return e.type
    return None


def _reply(sender, m, channel: str):
    """(replied?, text). Senders that can read the reply give its text; older ones only say yes or no."""
    after = _aware(m.sent_at)
    if hasattr(sender, "reply_text"):
        text = sender.reply_text(m.thread_id, after)
        return text is not None, text
    check = sender.replies_since if channel == "email" else sender.has_reply
    return bool(check(m.thread_id, after)), None


def _check_replies(run, store, senders, now, echo) -> None:
    known = {(e.message_id, e.type) for b in store.businesses(run.id) for e in store.events(b.id)}
    for m in store.messages(run.id):
        if not m.sent_at or not m.thread_id:
            continue
        sender = senders.get("email" if m.channel == "email" else "linkedin")
        try:
            if m.channel == "email" and sender:
                if sender.bounced(m.thread_id) and (m.id, "bounce") not in known:
                    store.add_event(Event(message_id=m.id, business_id=m.business_id, type="bounce", at=now))
                    if m.real_recipient:
                        store.suppress(m.real_recipient, "bounce")
                elif (m.id, "reply") not in known and (got := _reply(sender, m, "email"))[0]:
                    store.add_event(Event(message_id=m.id, business_id=m.business_id, type="reply",
                                          payload={"channel": "email", "text": got[1]}, at=now))
                    if m.real_recipient and "@" in m.real_recipient:
                        store.suppress(m.real_recipient, "replied: a person takes over")
            elif m.channel.startswith("linkedin") and sender and (hasattr(sender, "has_reply")
                                                                  or hasattr(sender, "reply_text")):
                if (m.id, "reply") not in known and (got := _reply(sender, m, "linkedin"))[0]:
                    store.add_event(Event(message_id=m.id, business_id=m.business_id, type="reply",
                                          payload={"channel": "linkedin", "text": got[1]}, at=now))
        except Exception as exc:  # noqa: BLE001 - a failed check must not block the rest
            echo(f"Reply check failed for message {m.id}: {exc}")


def _active(store, run) -> bool:
    msgs = store.messages(run.id)
    return any(not m.sent_at and not m.cancelled and m.approved for m in msgs)


def run_followup(store, settings, config, *, live: bool, simulate_days: int = 0, now: datetime | None = None,
                 senders: dict | None = None, client=None, sleep=time.sleep, echo=lambda *a, **k: None,
                 run=None, llm=None) -> dict[str, int]:
    """Follow up on one run, or (default) on every run that still has work pending."""
    if live and simulate_days:
        raise LiveSendRefused("--simulate-days is for demos and cannot be combined with --live.")
    runs = [run] if run else [r for r in store.runs() if _active(store, r)]
    senders = senders if senders is not None else default_senders(settings, client)
    total: dict[str, int] = {"stopped": 0}
    for r in runs:
        out = _followup_one(r, store, settings, config, live=live, simulate_days=simulate_days, now=now,
                            senders=senders, client=client, sleep=sleep, echo=echo, llm=llm)
        for k, v in out.items():
            total[k] = total.get(k, 0) + v
    return total


def _followup_one(run, store, settings, config, *, live, simulate_days, now, senders, client, sleep,
                  echo, llm=None) -> dict[str, int]:
    from .replies import detect_meetings, sort_replies

    real_now = _aware(now or datetime.now(timezone.utc))
    eff_now = real_now + timedelta(days=simulate_days)
    _check_replies(run, store, senders, real_now, echo)
    sorted_counts = sort_replies(run, store, settings, llm, now=real_now) if llm is not None else {}
    for kind, n in sorted_counts.items():
        echo(f"Replies sorted: {n} {kind.replace('_', ' ')}.")
    meetings = detect_meetings(run, store, senders, now=real_now)
    stopped = 0
    for b in store.businesses(run.id):
        reason = should_stop(store.events(b.id))
        if not reason:
            continue
        pending = [m for m in store.messages(run.id) if m.business_id == b.id and not m.sent_at and not m.cancelled
                   and m.kind == "sequence"]
        for m in pending:
            m.cancelled = True
            store.update_message(m)
        if pending:
            stopped += 1
            echo(f"Stopped {b.name}: {reason}.")
    counts = send_due(run, store, settings, config, live=live, now=eff_now, senders=senders, client=client,
                      sleep=sleep, echo=echo)
    return {**counts, "stopped": stopped, "meetings": meetings}
