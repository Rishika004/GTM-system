"""Find two or three people per account, one per lane role (economic buyer first)."""
from __future__ import annotations

from ..contacts import _seniority, linkedin_people, pick_contacts
from ..db import new_id
from ..lanes import Lane
from ..models import Business, Contact
from ..parallel import run_parallel
from ..sources.email_finder import is_generic
from ..verify import value_in_quote

MAX_PEOPLE = 3


def _email_for(name: str, ev) -> tuple[str | None, str]:
    """Only an address printed on the company's own pages: personal if it carries the first name, else generic."""
    site = [e.value.strip().lower() for e in ev
            if e.field == "email" and value_in_quote(e.field, e.value, e.quote)]
    first = (name.split() or [""])[0].lower()
    personal = [m for m in site if not is_generic(m) and first and first in m.split("@")[0]]
    if personal:
        return personal[0], "found"
    generic = [m for m in site if is_generic(m)]
    return (generic[0], "generic") if generic else (None, "none")


def _people_for(b: Business, lane: Lane, store, settings, client, *, offline: bool, run_id: str,
                max_calls: int | None) -> None:
    ev = store.evidence(b.id)
    site_people = [e for e in ev if e.field == "person"]
    used: set[str] = set()
    chosen: list[Contact] = []
    for i, (role_key, titles) in enumerate(lane.roles.items()):
        if len(chosen) >= MAX_PEOPLE:
            break
        found = linkedin_people(b.name, "", settings.serper_api_key, client, store, website=b.website,
                                offline=offline, run_id=run_id, gl=lane.gl, titles=titles, max_calls=max_calls)
        for name, title, sources in pick_contacts([*site_people, *found], titles):
            if name.lower() in used or _seniority(title, titles) >= len(titles):
                continue
            email, status = _email_for(name, ev)
            chosen.append(Contact(id=new_id(), business_id=b.id, role="primary" if i == 0 else "backup",
                                  name=name, title=title, email=email, email_status=status, sources=sources,
                                  linkedin_url=next((u for u in sources if "linkedin.com/in/" in u), None),
                                  role_key=role_key))
            used.add(name.lower())
            break
    store.delete_contacts(b.id)
    for c in chosen:
        store.upsert_contact(c)


def find_people(run, lane: Lane, store, settings, client, *, offline: bool = False, workers: int = 8, only=None,
                max_calls: int | None = None) -> None:
    todo = [b for b in store.businesses(run.id) if "people" not in b.stage_done and b.status != "rejected"
            and (only is None or b.id in only)]

    def one(b: Business) -> None:
        _people_for(b, lane, store, settings, client, offline=offline, run_id=run.id, max_calls=max_calls)
        b.stage_done = [*b.stage_done, "people"]
        store.upsert_business(b)

    run_parallel(one, todo, workers)
