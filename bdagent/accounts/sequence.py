"""The rest of the sequence after the first touch, and approving it account by account.

Day 3 email bump, day 6 LinkedIn message, day 10 last email (config `followup_days`). Each follow-up passes the
same claims check as the first message: redrafted once, then dropped and logged.
"""
from __future__ import annotations

import csv
import re
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from ..db import new_id
from ..lanes import Lane
from ..models import Business, Contact, Event, Evidence, Message
from ..outreach_text import OPT_OUT
from ..parallel import run_parallel
from ..lanes import load_client
from .draft import _prompt, speaks_as_staff, unsupported_claims

FOLLOWUP_STEPS = (("email", 3), ("linkedin_dm", 6), ("email", 10))
MAX_FOLLOWUP_WORDS = 70
MAX_DM_CHARS = 500
YES = re.compile(r"^\s*(y|yes|true|1|✓|x)\s*$", re.I)

def system_prompt(sender: str, name: str, short: str) -> str:
    return SYSTEM.format(sender=sender, name=name, short=short)


SYSTEM = f"""You write three short follow-ups from {{sender}}, a business-development associate writing as herself
about {{name}} to one person who has not replied to her first email. {{short}} is always "{{name}}" or
"they": never "we", "our" or "I work at {{short}}".
Rules:
- Use ONLY the facts given. No other numbers, prices, customers, partners or dates.
- bump: a day-3 email reply in the same thread, at most {MAX_FOLLOWUP_WORDS} words, adds one different fact from
  the list, no guilt-tripping, signed with the sender's first name.
- linkedin_dm: a day-6 LinkedIn message after they accepted the invite, at most {MAX_DM_CHARS} characters.
- final: a day-10 last email, at most {MAX_FOLLOWUP_WORDS} words, says this is the last note and leaves the door open.
- No links. Do not add an opt-out line (it is added for you). Never tell them what they care about."""


class FollowUps(BaseModel):
    bump: str
    linkedin_dm: str
    final: str


def _problems(f: FollowUps, facts, allowed) -> list[str]:
    text = f"{f.bump}\n{f.linkedin_dm}\n{f.final}"
    out = unsupported_claims(text, facts, allowed)
    short = load_client().short_name
    if speaks_as_staff(text, short):
        out.append(f"speaks as {short} staff")
    for name, body in (("bump", f.bump), ("final", f.final)):
        if len(body.split()) > MAX_FOLLOWUP_WORDS:
            out.append(f"{name} over {MAX_FOLLOWUP_WORDS} words")
    if len(f.linkedin_dm) > MAX_DM_CHARS:
        out.append(f"LinkedIn message over {MAX_DM_CHARS} characters")
    if re.search(r"https?://|www\.", text):
        out.append("links")
    return out


def _with_opt_out(body: str) -> str:
    body = body.strip()
    return body if body.endswith(OPT_OUT) else f"{body}\n\n{OPT_OUT}"


def draft_sequence(b: Business, facts: list[Evidence], c: Contact, first: Message, lane: Lane, allowed: list[str],
                   settings, llm, *, store=None) -> list[Message]:
    org = load_client()
    system = system_prompt(settings.sender_name, org.name, org.short_name)
    ok = [*allowed, b.name, c.name, c.title or "", settings.sender_name, *lane.angle.values()]
    prompt = _prompt(b, c, facts, lane, allowed, settings) + f"\n\nTheir first email was:\n{first.body}"
    f = llm.json(system, prompt, FollowUps)
    issues = _problems(f, facts, ok)
    if issues:
        f = llm.json(system, prompt + "\n\nYour last draft had these problems; remove them: " + "; ".join(issues),
                     FollowUps)
        issues = _problems(f, facts, ok)
    if issues:
        if store is not None:
            store.add_event(Event(business_id=b.id, type="followups_dropped", at=datetime.now(timezone.utc),
                                  payload={"contact": c.name, "claims": issues}))
        return []
    subject = first.subject or ""
    subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    bodies = {3: _with_opt_out(f.bump), 6: f.linkedin_dm.strip(), 10: _with_opt_out(f.final)}
    return [Message(id=new_id(), contact_id=c.id, business_id=b.id, channel=ch, step=step,
                    subject=subject if ch == "email" else None, body=bodies[step])
            for ch, step in FOLLOWUP_STEPS]


def draft_all_sequences(run, lane: Lane, store, settings, llm, *, workers: int = 8) -> None:
    from ..lanes import load_allowed_facts

    allowed = load_allowed_facts()
    todo = [b for b in store.businesses(run.id) if "draft" in b.stage_done and "sequence" not in b.stage_done]

    def one(b: Business) -> None:
        facts, msgs = store.evidence(b.id), store.business_messages(b.id)
        for c in store.contacts(b.id):
            first = next((m for m in msgs if m.contact_id == c.id and m.channel == "email" and m.step == 0
                          and m.kind == "sequence"), None)
            if first is None or any(m.contact_id == c.id and m.step > 0 for m in msgs):
                continue
            for m in draft_sequence(b, facts, c, first, lane, allowed, settings, llm, store=store):
                store.add_message(m)
        b.stage_done = [*b.stage_done, "sequence"]
        store.upsert_business(b)

    run_parallel(one, todo, workers)


def checked_ranks(path: Path | str, *, tab: str | None = None) -> set[int]:
    """Ranks whose "Checked by you" cell says yes, from an accounts.csv or one lane tab of the Excel file."""
    path = Path(path)
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb[tab] if tab else wb.worksheets[0]
        rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
    else:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
    if not rows:
        return set()
    header = [h.strip() for h in rows[0]]
    col = header.index("Checked by you")
    out = set()
    for r in rows[1:]:
        if len(r) > col and YES.match(r[col] or "") and r[0].strip().isdigit():
            out.add(int(r[0]))
    return out


def approve_accounts(run, store, ranks: set[int]) -> int:
    """Approve every sequence message of the accounts with these ranks. Replies are approved one by one."""
    ids = {b.id for b in store.businesses(run.id) if b.rank in ranks}
    n = 0
    for m in store.messages(run.id):
        if m.business_id in ids and m.kind == "sequence" and not m.approved and not m.sent_at:
            m.approved = True
            store.update_message(m)
            n += 1
    return len(ids) if n else 0
