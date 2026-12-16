"""Score accounts with the lane's weights and rank the verified ones."""
from __future__ import annotations

from datetime import date

from ..dates import freshness
from ..lanes import Lane
from ..models import Business, Contact, Evidence
from .check import _signal_line, _when, corroborated, signal_weight

HIGH_TOP = 5
MEDIUM_TOP = 10


def _signal_weights(b: Business, facts: list[Evidence], today: date) -> list[tuple[Evidence, float, bool]]:
    out = []
    for e in facts:
        if e.field.startswith("signal:") and e.verified:
            corr = corroborated(e, facts, b)
            out.append((e, signal_weight(e, corr, today), corr))
    return out


def _primary(contacts: list[Contact]) -> Contact | None:
    return next((c for c in contacts if c.role == "primary"), None)


def score_account(b: Business, facts: list[Evidence], contacts: list[Contact], lane: Lane,
                  today: date) -> tuple[float, dict[str, float]]:
    sig = _signal_weights(b, facts, today)
    text = " ".join(f"{e.value} {e.quote}" for e in facts if e.verified).lower()
    primary = _primary(contacts)
    br: dict[str, float] = {}
    for name, comp in lane.components.items():
        if comp.kind == "signals":
            total = sum(w for e, w, _ in sig if e.field.split(":", 1)[1] in comp.signals)
            v = min(1.0, total / comp.cap) if comp.cap else 0.0
        elif comp.kind == "keywords":
            v = 1.0 if any(k.lower() in text for k in comp.keywords) else 0.0
        elif comp.kind == "fit":
            v = lane.fit_tiers.get(b.sub_type or "", 0.5)
        elif comp.kind == "timing":
            dates = [_when(e, today) for e, _, _ in sig]
            known = [d for d in dates if d]
            v = freshness(max(known), today) if known else (0.5 if sig else 0.0)
        elif comp.kind == "contact":
            v = 0.0 if primary is None else 1.0 if (primary.confidence == "verified" and primary.title_current) else 0.5
        else:  # reach
            c = primary or (contacts[0] if contacts else None)
            v = 0.0 if c is None else 1.0 if c.email_status == "found" and c.email else \
                0.7 if c.linkedin_url else 0.2 if c.email_status == "generic" and c.email else 0.0
        br[name] = round(v, 4)
    total = round(sum(lane.weights[k] * br[k] for k in br), 4)
    return total, br


def rank_accounts(run, lane: Lane, store, *, today: date, target: int) -> list[Business]:
    """Rank every verified account; returns the top `target` (all ranked ones are stored with their rank)."""
    scored: list[tuple[float, Business, bool]] = []
    for b in store.businesses(run.id):
        facts, contacts = store.evidence(b.id), store.contacts(b.id)
        b.score, b.score_breakdown = score_account(b, facts, contacts, lane, today)
        sig = sorted(_signal_weights(b, facts, today), key=lambda t: -t[1])
        lines = list(dict.fromkeys(_signal_line(e, corr, today) for e, _, corr in sig))
        b.why = "; ".join(lines[:2]) or None
        b.rank, b.priority = None, None
        primary = _primary(contacts)
        scored.append((b.score, b, primary is not None and primary.confidence != "dropped"))
    ranked = sorted((t for t in scored if t[1].status == "verified"), key=lambda t: (-t[0], t[1].name.lower()))
    for i, (_, b, has_contact) in enumerate(ranked, start=1):
        b.rank = i
        b.priority = "High" if i <= HIGH_TOP and has_contact else "Medium" if i <= MEDIUM_TOP else "Low"
    for _, b, _ in scored:
        store.upsert_business(b)
    return [b for _, b, _ in ranked][:target]
