"""From found accounts to booked meetings, counted by account (not by message), per lane."""
from __future__ import annotations

from .lanes import lane_of

STAGES = ["Accounts found", "Passed every check", "Ranked", "Drafted", "Approved", "Contacted", "Replied",
          "Interested", "Meetings booked"]
FUNNEL_COLUMNS = ["Lane", *STAGES, "Reply rate", "Meeting rate"]


def funnel(run, store) -> dict[str, int]:
    biz = store.businesses(run.id)
    msgs = [m for m in store.messages(run.id) if m.kind == "sequence"]
    events = {b.id: store.events(b.id) for b in biz}

    def has(pred) -> int:
        return sum(1 for b in biz if pred(b))

    def any_msg(b, cond) -> bool:
        return any(m.business_id == b.id and cond(m) for m in msgs)

    def any_event(b, cond) -> bool:
        return any(cond(e) for e in events[b.id])

    return {
        "Accounts found": len(biz),
        "Passed every check": has(lambda b: b.status == "verified"),
        "Ranked": has(lambda b: b.rank is not None),
        "Drafted": has(lambda b: any_msg(b, lambda m: True)),
        "Approved": has(lambda b: any_msg(b, lambda m: m.approved)),
        "Contacted": has(lambda b: any_msg(b, lambda m: m.sent_at is not None)),
        "Replied": has(lambda b: any_event(b, lambda e: e.type == "reply")),
        "Interested": has(lambda b: any_event(b, lambda e: e.type == "reply_sorted"
                                              and e.payload.get("kind") == "interested")),
        "Meetings booked": has(lambda b: any_event(b, lambda e: e.type == "meeting_booked")),
    }


def _rate(n: int, d: int) -> str:
    return f"{round(100 * n / d)}%" if d else "-"


def funnel_rows(runs, store) -> list[list[str]]:
    rows = []
    for r in runs:
        f = funnel(r, store)
        rows.append([lane_of(r.industry) or r.industry, *(str(f[s]) for s in STAGES),
                     _rate(f["Replied"], f["Contacted"]), _rate(f["Meetings booked"], f["Contacted"])])
    return rows
