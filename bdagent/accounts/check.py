"""Check every account fact: the quote is on its page, the page is about this company, the signal has a
second source, and the people still hold the titles we found them under."""
from __future__ import annotations

import re
from datetime import date

from rapidfuzz import fuzz

from ..dates import freshness, parse_date
from ..domains import domain_of
from ..lanes import Lane
from ..models import Business, Contact, Evidence
from ..verify import _same_person, linkedin_ok, normalise_text, person_confidence, quote_supported, source_type, \
    value_in_quote
from .discover import registrable

CURRENT_DAYS = 365
ONE_WORD_SUFFIXES = ("inc", "labs", "lab", "ai", "corp", "corporation", "ltd", "limited", "llc",
                     "technologies", "cloud", "capital", "partners", "group", "infrastructure", "pvt")


def about_this_company(b: Business, page_text: str) -> bool:
    """The page names the company by its full name (or its domain); a shared first word is not enough."""
    text = page_text or ""
    dom = registrable(b.website)
    if dom and dom in text.lower():
        return True
    name, page = normalise_text(b.name), normalise_text(text)
    if not name or not page:
        return False
    padded = f" {page} "
    if len(name.split()) > 1:
        return f" {name} " in padded  # the whole name, word for word: "came together again" is not Together AI
    # A one-word name ("Lambda") must come with a company word, else "AWS Lambda" would count.
    return any(f" {name} {s} " in padded for s in ONE_WORD_SUFFIXES)


def _when(e: Evidence, today: date) -> date | None:
    raw = (e.date or "").strip()
    if re.match(r"\d{4}-\d{2}-\d{2}", raw):
        raw = raw[:10]
    return parse_date(raw, today)


def signal_weight(e: Evidence, corroborated: bool, today: date) -> float:
    if not e.verified:
        return 0.0
    return freshness(_when(e, today), today) * (1.0 if corroborated else 0.5)


def _numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", s)}


def corroborated(e: Evidence, all_facts: list[Evidence], b: Business) -> bool:
    own = registrable(b.website)
    here = registrable(e.source_url)
    for f in all_facts:
        if f is e or not f.verified or f.field != e.field or f.source_url == e.source_url:
            continue
        there = registrable(f.source_url)
        if there != own and there == here:
            continue
        if fuzz.token_set_ratio(normalise_text(e.value), normalise_text(f.value)) >= 80:
            return True
        if _numbers(e.value) & _numbers(f.value):
            return True
    return False


def _check_fact(e: Evidence, b: Business, store, threshold: int) -> bool:
    page = store.page(e.source_url) or ""
    if not quote_supported(e.quote, page, threshold) or not value_in_quote(e.field, e.value, e.quote):
        return False
    if e.field.startswith("signal:") and registrable(e.source_url) != registrable(b.website):
        return about_this_company(b, page)
    return True


def _source_ok(c: Contact, url: str, b: Business, store, client, offline: bool) -> bool:
    if source_type(url) == "linkedin":
        return linkedin_ok(url, c.name, client, store, offline=offline)
    return quote_supported(c.name, store.page(url) or "")


def _title_current(c: Contact, b: Business, people: list[Evidence], store, today: date) -> bool:
    own = registrable(b.website)
    for url in c.sources:
        if registrable(url) == own and quote_supported(c.name, store.page(url) or ""):
            return True
        if source_type(url) == "linkedin" and about_this_company(b, store.page(url) or ""):
            return True
    for e in people:
        when = _when(e, today)
        if _same_person(e.value.split("|")[0], c.name) and when and (today - when).days < CURRENT_DAYS:
            return True
    return False


def _check_people(b: Business, lane: Lane, people: list[Evidence], store, client, today: date,
                  offline: bool) -> Contact | None:
    order = {k: i for i, k in enumerate(lane.roles)}
    keep: list[Contact] = []
    for c in store.contacts(b.id):
        c.sources = [u for u in dict.fromkeys(c.sources) if _source_ok(c, u, b, store, client, offline)]
        if not c.sources:
            continue
        c.confidence = person_confidence(c.name, c.sources)
        c.title_current = _title_current(c, b, people, store, today)
        keep.append(c)
    keep.sort(key=lambda c: (not c.title_current, order.get(c.role_key or "", len(order))))
    store.delete_contacts(b.id)
    primary = None
    for c in keep:
        c.role = "primary" if primary is None and c.title_current else "backup"
        primary = primary or (c if c.role == "primary" else None)
        store.upsert_contact(c)
    return primary


def _signal_line(e: Evidence, corr: bool, today: date) -> str:
    when = _when(e, today)
    kind = e.field.split(":", 1)[1]
    return f"{kind}: {e.value} ({when.isoformat() if when else 'date not found'})" + ("" if corr else " (1 source)")


def check_accounts(run, lane: Lane, store, settings, client, *, today: date, threshold: int = 90,
                   offline: bool = False, only=None) -> dict[str, int]:
    counts = {"verified": 0, "needs_review": 0, "rejected": 0}
    for b in store.businesses(run.id):
        if only is not None and b.id not in only:
            continue
        if b.status == "rejected" or "check" in b.stage_done:
            counts[b.status] = counts.get(b.status, 0) + 1
            continue
        checked = [e.model_copy(update={"verified": _check_fact(e, b, store, threshold)})
                   for e in store.evidence(b.id)]
        store.replace_evidence(b.id, checked)
        signals = [e for e in checked if e.field.startswith("signal:") and e.verified]
        lines = [_signal_line(e, corroborated(e, checked, b), today) for e in signals]
        b.signals = list(dict.fromkeys(lines))
        people = [e for e in checked if e.field == "person" and e.verified]
        primary = _check_people(b, lane, people, store, client, today, offline)
        has_signal = any(signal_weight(e, corroborated(e, checked, b), today) > 0 for e in signals)
        if b.status == "needs_review" and b.reject_reason == "no readable website":
            pass
        elif primary is None:
            b.status, b.reject_reason = "needs_review", "no named decision-maker found"
        elif not has_signal and "seed" not in b.stage_done:
            b.status, b.reject_reason = "needs_review", "no current signal"
        else:
            b.status, b.reject_reason = "verified", None
        b.stage_done = [*b.stage_done, "check"]
        store.upsert_business(b)
        counts[b.status] += 1
    return counts
