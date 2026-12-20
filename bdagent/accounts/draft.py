"""First-touch drafts per person: an email and a LinkedIn invite, from the sender as herself.

Every number and name in a draft must come from the account's checked facts or from the client's
allowed facts. A draft that claims more is redrafted once, then dropped (and the drop is logged).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from ..db import new_id
from ..lanes import Lane, load_client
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
          "dec", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "q1", "q2", "q3", "q4", "ceo", "cto",
          "cfo", "coo", "vp", "head", "founder", "co", "md", "u", "us"}
WE_WORDS = re.compile(r"\b(we|We|our|Our|us|ours|Ours|we're|We're|we've|We've)\b")
PRICE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?\s*(?:[MBK]\b|million|billion)?[^.\n]{0,12}?\b(?:per|/|an|a)\s*[A-Za-z-]+", re.I)
STOP_AFTER_NUMBER = {"to", "in", "of", "and", "the", "a", "an", "on", "or", "for", "by", "at", "from", "with"}
OUR_THINGS = r"our (clusters|gpus|capacity|factories|team|sites)"


def speaks_as_staff(text: str, short: str) -> bool:
    """True when a message talks as the client's own staff instead of about the client."""
    s = re.escape(short)
    return bool(re.search(rf"\b(I work (at|for) {s}|we at {s}|{OUR_THINGS}|my team at {s}|I'm (from|with) {s}"
                          rf"|I am (from|with) {s})\b", text, re.I))


def system_prompt(sender: str, name: str, short: str) -> str:
    return f"""You write a short first message from {sender}, a business-development associate writing as
herself, introducing {name} to one person. {short} is always "{name}" or "they" (third person):
never "we", "our" or "I work at {short}".
Rules:
- Use ONLY the facts given about the account and the facts given about {name}. No other numbers, prices,
  customers, partners or dates. If a fact is not given, leave it out.
- email_body: plain text, at most {MAX_EMAIL_WORDS} words, no links, start with "Hi <first name>,", mention one
  checked fact about their company, one {short} fact that matters for their role, then ask for a short call.
  Sign off with the sender's first name. Do not add an opt-out line (it is added for you).
- Never tell the recipient what they focus on or care about; say only what {name} offers.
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
    units = [" ".join(re.findall(r"[a-z0-9]+", s.lower().replace(",", ""))) for s in sources]
    for m in PRICE.finditer(text):
        if " ".join(m.group().lower().split()) not in " ".join(blob.lower().split()):
            bad.append(m.group().strip())  # a price must be stated in the facts word for word
    for m in NUMBER.finditer(text):
        nxt = re.match(r"\s*([A-Za-z][A-Za-z0-9-]*)", text[m.end():])
        word = nxt.group(1).lower().split("-")[0] if nxt else ""
        num = _norm_num(m.group())
        if num in known_numbers and word and word not in STOP_AFTER_NUMBER and not any(
                re.search(rf"(?<![\d.]){re.escape(num)}(?![\d])", u) and re.search(rf"\b{re.escape(word)}", u)
                for u in units):
            bad.append(f"{m.group().strip()} {nxt.group(1)}")  # the number is real, but not about this
            continue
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
    for m in WE_WORDS.finditer(text):
        bad.append(f'"{m.group()}" (write as yourself; the client in the third person)')
    return list(dict.fromkeys(bad))


def _problems(d: Draft, facts, allowed) -> list[str]:
    text = f"{d.subject}\n{d.email_body}\n{d.linkedin_note}"
    out = unsupported_claims(text, facts, allowed)
    org = load_client()
    if speaks_as_staff(text, org.short_name):
        out.append(f"speaks as {org.short_name} staff (write as yourself, {org.short_name} in the third person)")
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
            f"(role: {c.role_key}). What to offer this person (the client's pitch, not their own goal): "
            f"{lane.angle.get(c.role_key or '', '')}\n"
            f"Checked facts about {b.name}:\n" + ("\n".join(checked) or "- (none)") +
            f"\nFacts about {load_client().name} you may use:\n" + "\n".join(f"- {a}" for a in allowed))


def draft_account(b: Business, facts: list[Evidence], contacts: list[Contact], lane: Lane, allowed: list[str],
                  settings, llm, *, store=None) -> list[Message]:
    msgs: list[Message] = []
    org = load_client()
    system = system_prompt(settings.sender_name, org.name, org.short_name)
    for c in contacts:
        names = [b.name, c.name, c.title or "", settings.sender_name, *lane.angle.values()]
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


def draft_all_accounts(run, lane: Lane, store, settings, llm, out_dir: Path, *, workers: int = 8,
                       target: int | None = None) -> None:
    from ..lanes import load_allowed_facts

    allowed = load_allowed_facts()
    todo = [b for b in store.businesses(run.id) if b.rank is not None and "draft" not in b.stage_done
            and (target is None or b.rank <= target)]

    def one(b: Business) -> None:
        facts, contacts = store.evidence(b.id), store.contacts(b.id)
        write_brief(b, facts, contacts, lane, allowed, Path(out_dir))
        for m in draft_account(b, facts, contacts, lane, allowed, settings, llm, store=store):
            store.add_message(m)
        b.stage_done = [*b.stage_done, "draft"]
        store.upsert_business(b)

    run_parallel(one, todo, workers)
