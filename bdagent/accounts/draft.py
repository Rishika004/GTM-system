"""First-touch drafts per person: an email and a LinkedIn invite, from the sender as herself.

Every number and name in a draft must come from the account's checked facts or from Curiosity's
allowed facts. A draft that claims more is redrafted once, then dropped (and the drop is logged).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from ..db import new_id
from ..lanes import Lane
from ..models import Business, Contact, Event, Evidence, Message
from ..outreach_text import OPT_OUT
from ..parallel import run_parallel
from .brief import write_brief

MAX_EMAIL_WORDS = 120
MAX_NOTE_CHARS = 280
NUMBER = re.compile(r"(?<![\w$.,])\$?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|MW|GPUs?|[MBK])\b)?")
CAPITAL_WORD = re.compile(r"\b[A-Z][A-Za-z0-9&]*")
COMMON = {"i", "hi", "hello", "dear", "hey", "best", "thanks", "thank", "regards", "cheers", "warm", "kind",
          "congrats", "congratulations", "would", "could", "happy", "glad", "looking", "if", "the", "a", "an",
          "we", "you", "your", "it", "this", "that", "saw", "noticed", "quick", "re", "ps", "p", "s", "linkedin",
          "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov",
          "dec", "monday", "tuesday", "wednesday", "thursday", "friday", "q1", "q2", "q3", "q4", "ceo", "cto",
          "cfo", "coo", "vp", "head", "founder", "co", "md", "u", "us"}
INSIDER = re.compile(r"\b(I work (at|for) Curiosity|we at Curiosity|our (clusters|gpus|capacity|factories|team|sites)"
                     r"|my team at Curiosity|I'm (from|with) Curiosity|I am (from|with) Curiosity)\b", re.I)

SYSTEM = f"""You write a short first message from {{sender}}, a business-development associate writing as
herself, introducing Curiosity AI to one person. Curiosity is always "Curiosity AI" or "they" (third person):
never "we", "our" or "I work at Curiosity".
Rules:
- Use ONLY the facts given about the account and the facts given about Curiosity AI. No other numbers, prices,
  customers, partners or dates. If a fact is not given, leave it out.
- email_body: plain text, at most {MAX_EMAIL_WORDS} words, no links, start with "Hi <first name>,", mention one
  checked fact about their company, one Curiosity fact that matters for their role, then ask for a short call.
  Sign off with the sender's first name. Do not add an opt-out line (it is added for you).
- subject: under 8 words, no clickbait.
- linkedin_note: at most {MAX_NOTE_CHARS} characters, same rules."""


class Draft(BaseModel):
    subject: str
    email_body: str
    linkedin_note: str


def _norm_num(s: str) -> str:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s)
    return m.group().replace(",", "") if m else ""


def unsupported_claims(text: str, facts: list[Evidence], allowed: list[str]) -> list[str]:
    """Numbers and capitalised names in `text` that no checked fact or allowed fact backs."""
    sources = [*allowed, *(f"{e.value} {e.quote} {e.date or ''}" for e in facts if e.verified)]
    blob = " ".join(sources)
    known_numbers = {_norm_num(m.group()) for m in NUMBER.finditer(blob)}
    known_words = {w.lower() for w in re.findall(r"[A-Za-z0-9&]+", blob)}
    bad: list[str] = []
    for m in NUMBER.finditer(text):
        if _norm_num(m.group()) not in known_numbers:
            bad.append(m.group().strip())
            continue
        unit = re.search(r"(%|MW|GPUs?|[MBK])$", m.group().strip())
        if unit and unit.group() in "MBK" and m.group().strip() not in blob \
                and not re.search(re.escape(_norm_num(m.group())) + r"\s?(million|billion|[MBK]\b)", blob.replace(",", "")):
            bad.append(m.group().strip())
    for m in CAPITAL_WORD.finditer(text):
        w = m.group()
        if w.lower() in COMMON or w.lower() in known_words:
            continue
        before = text[:m.start()].rstrip()
        sentence_start = not before or before.endswith((".", "!", "?", ":"))
        if sentence_start and not re.search(r"[A-Z0-9]", w[1:]):
            continue  # "Great", "Curious": capitalised only because a sentence starts; names like OpenAI still count
        bad.append(w)
    return list(dict.fromkeys(bad))


def _problems(d: Draft, facts, allowed) -> list[str]:
    text = f"{d.subject}\n{d.email_body}\n{d.linkedin_note}"
    out = unsupported_claims(text, facts, allowed)
    if INSIDER.search(text):
        out.append("speaks as Curiosity staff (write as yourself, Curiosity in the third person)")
    if len(d.email_body.split()) > MAX_EMAIL_WORDS:
        out.append(f"email over {MAX_EMAIL_WORDS} words")
    if len(d.linkedin_note) > MAX_NOTE_CHARS:
        out.append(f"LinkedIn note over {MAX_NOTE_CHARS} characters")
    if re.search(r"https?://|www\.", d.email_body):
        out.append("links in the email")
    return out


def _prompt(b: Business, c: Contact, facts, lane: Lane, allowed, settings) -> str:
    checked = [f"- {e.field}: {e.value} (\"{e.quote}\")" for e in facts if e.verified and e.field != "person"]
    return (f"Sender: {settings.sender_name}\nRecipient: {c.name}, {c.title or ''} at {b.name} "
            f"(role: {c.role_key}). What this role cares about: {lane.angle.get(c.role_key or '', '')}\n"
            f"Checked facts about {b.name}:\n" + ("\n".join(checked) or "- (none)") +
            "\nFacts about Curiosity AI you may use:\n" + "\n".join(f"- {a}" for a in allowed))


def draft_account(b: Business, facts: list[Evidence], contacts: list[Contact], lane: Lane, allowed: list[str],
                  settings, llm, *, store=None) -> list[Message]:
    msgs: list[Message] = []
    system = SYSTEM.replace("{sender}", settings.sender_name)
    for c in contacts:
        names = [b.name, c.name, settings.sender_name, *lane.angle.values()]
        ok_texts = [*allowed, *names]
        prompt = _prompt(b, c, facts, lane, allowed, settings)
        d = llm.json(system, prompt, Draft)
        issues = _problems(d, facts, ok_texts)
        if issues:
            d = llm.json(system, prompt + "\n\nYour last draft had these problems; remove them: " + "; ".join(issues),
                         Draft)
            issues = _problems(d, facts, ok_texts)
        if issues:
            if store is not None:
                store.add_event(Event(business_id=b.id, type="draft_dropped", at=datetime.now(timezone.utc),
                                      payload={"contact": c.name, "claims": issues}))
            continue
        body = d.email_body.strip()
        if not body.endswith(OPT_OUT):
            body = f"{body}\n\n{OPT_OUT}"
        msgs.append(Message(id=new_id(), contact_id=c.id, business_id=b.id, channel="email", step=0,
                            subject=d.subject.strip(), body=body))
        msgs.append(Message(id=new_id(), contact_id=c.id, business_id=b.id, channel="linkedin_invite", step=0,
                            body=d.linkedin_note.strip()))
    return msgs


def draft_all_accounts(run, lane: Lane, store, settings, llm, out_dir: Path, *, workers: int = 8) -> None:
    from ..lanes import load_allowed_facts

    allowed = load_allowed_facts()
    todo = [b for b in store.businesses(run.id) if b.rank is not None and "draft" not in b.stage_done]

    def one(b: Business) -> None:
        facts, contacts = store.evidence(b.id), store.contacts(b.id)
        write_brief(b, facts, contacts, lane, allowed, Path(out_dir))
        for m in draft_account(b, facts, contacts, lane, allowed, settings, llm, store=store):
            store.add_message(m)
        b.stage_done = [*b.stage_done, "draft"]
        store.upsert_business(b)

    run_parallel(one, todo, workers)
