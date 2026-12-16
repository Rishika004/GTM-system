"""Find accounts: a reviewed seed list plus companies named in recent news that matches the lane's signals."""
from __future__ import annotations

import csv
from datetime import date

from pydantic import BaseModel

from ..db import new_id
from ..dates import parse_date
from ..domains import domain_of, normalise_name
from ..lanes import Lane
from ..models import Business, Evidence
from ..sources.search import cached_serper

NAME_SUFFIXES = {"inc", "ltd", "limited", "llc", "corp", "corporation", "co", "company", "the", "pvt", "private",
                 "plc", "gmbh", "sa", "holdings", "group"}
NOT_A_COMPANY_SITE = {"linkedin", "wikipedia", "crunchbase", "bloomberg", "reuters", "techcrunch", "forbes",
                      "youtube", "twitter", "x", "facebook", "pitchbook", "glassdoor", "indeed", "medium"}
SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}
NEWS_KINDS_SKIPPED = {"gpu_hiring"}  # job titles, searched per account when it is read (Task 5), not news


class NamedCompanies(BaseModel):
    companies: list[str]


NAMES_SYSTEM = ("You read news headlines and snippets and list the companies the prompt asks for. Return only "
                "company names exactly as written in the text. Leave out news outlets and anyone the prompt "
                "says to leave out.")


def registrable(url_or_domain: str | None) -> str | None:
    """blog.together.ai/post -> together.ai; www.yotta.co.in -> yotta.co.in."""
    d = domain_of((url_or_domain or "").strip())
    if not d:
        return None
    parts = d.split(".")
    if len(parts) >= 3 and parts[-2] in SECOND_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def load_seeds(path: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Read name,domain rows. Returns clean unique pairs and one message per row that cannot be used."""
    pairs: list[tuple[str, str]] = []
    bad: list[str] = []
    seen: set[str] = set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header = {(h or "").strip().lower() for h in (reader.fieldnames or [])}
        if not {"name", "domain"} <= header:
            raise ValueError(f"{path}: the first row must name the columns name,domain "
                             f"(found: {', '.join(reader.fieldnames or []) or 'nothing'})")
        for i, row in enumerate(reader, start=2):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if isinstance(k, str)}
            name, dom = row.get("name", ""), registrable(row.get("domain", ""))
            if not name and not row.get("domain"):
                continue  # blank line
            if dom and _shared_host(row.get("domain", "")):
                bad.append(f"row {i}: {name or '(no name)'} has a shared site ({row.get('domain')}), not its own domain")
                continue
            if not name or not dom or "." not in dom:
                bad.append(f"row {i}: {name or '(no name)'} has no usable domain")
                continue
            if dom in seen:
                continue
            seen.add(dom)
            pairs.append((name, dom))
    return pairs, bad


SHARED_HOST_SUFFIXES = ("github.io", "wordpress.com", "blogspot.com", "medium.com", "notion.site", "wixsite.com",
                        "linktr.ee", "google.com", "sites.google.com")


def _shared_host(raw: str) -> bool:
    d = domain_of(raw.strip()) or ""
    stem = (registrable(raw) or "").split(".")[0]
    return stem in NOT_A_COMPANY_SITE or any(d == s or d.endswith("." + s) for s in SHARED_HOST_SUFFIXES)


def _name_words(name: str) -> list[str]:
    return [w for w in normalise_name(name).split() if w not in NAME_SUFFIXES]


def _stem_matches(name: str, domain: str) -> bool:
    stem = domain.split(".")[0]
    words = _name_words(name)
    if not words or stem in NOT_A_COMPANY_SITE or len(stem) < 2:
        return False
    compact = "".join(words)
    return stem == compact or stem == words[0] or (len(stem) >= 4 and (stem in compact or compact in stem))


def _official_domain(name: str, lane: Lane, store, settings, client, *, offline, run_id, max_calls) -> str | None:
    hits = cached_serper(f'"{name}" official site', settings.serper_api_key, client, store, offline=offline,
                         run_id=run_id, gl=lane.gl, max_calls=max_calls)
    for h in hits:
        dom = registrable(h.get("link"))
        if dom and _stem_matches(name, dom):
            return dom
    return None


def _mentions(name: str, hit: dict) -> bool:
    words = _name_words(name)
    text = f" {normalise_name(hit.get('title', '') + ' ' + hit.get('snippet', ''))} "
    return bool(words) and f" {' '.join(words)} " in text


def _known_domains(run, store) -> dict[str, str]:
    """Domains already found by any run of the same lane (this one included) -> the run that has it."""
    out: dict[str, str] = {}
    for r in store.runs():
        if r.industry != run.industry:
            continue
        for b in store.businesses(r.id):
            d = registrable(b.website)
            if d:
                out.setdefault(d, r.id)
    return out


def discover_accounts(run, lane: Lane, store, settings, client, *, seeds: list[tuple[str, str]], llm, today: date,
                      offline: bool = False, max_calls: int | None = None, echo=lambda *a: None) -> int:
    """Create one candidate Business per new domain; attach each news hit as an unchecked signal."""
    known = _known_domains(run, store)
    by_domain: dict[str, Business] = {b.website and registrable(b.website): b for b in store.businesses(run.id)}
    created = 0

    def account(name: str, dom: str, seed: bool = False) -> Business | None:
        nonlocal created
        if dom in by_domain:
            return by_domain[dom]
        if dom in known:
            if seed:
                echo(f"Seed {name} ({dom}) skipped: already found by run {known[dom]} of this lane "
                     f"(continue that run with bdagent accounts --resume {known[dom]}).")
            return None
        b = Business(id=new_id(), run_id=run.id, name=name, website=f"https://{dom}", city=lane.region,
                     status="candidate", stage_done=["seed", "discover"] if seed else ["discover"])
        store.upsert_business(b)
        by_domain[dom] = b
        known[dom] = run.id
        created += 1
        return b

    for name, dom in seeds:
        account(name, registrable(dom) or dom, seed=True)

    for kind, queries in lane.signal_queries.items():
        if kind in NEWS_KINDS_SKIPPED:
            continue
        for q in queries:
            hits = [h for h in cached_serper(q, settings.serper_api_key, client, store, offline=offline,
                                             run_id=run.id, gl=lane.gl, kind="news", max_calls=max_calls)
                    if h.get("link")]
            if not hits:
                continue
            listing = "\n".join(f"- {h['title']}: {h.get('snippet', '')}" for h in hits)
            names = llm.json(NAMES_SYSTEM, f"Lane: {lane.name} ({', '.join(lane.lane_words[:6])}).\n"
                                           f"Which companies to name: {lane.names_hint}\n{listing}",
                             NamedCompanies).companies
            for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
                about = [h for h in hits if _mentions(name, h)]
                if not about:
                    continue
                dom = _official_domain(name, lane, store, settings, client, offline=offline, run_id=run.id,
                                       max_calls=max_calls)
                b = account(name, dom) if dom else None
                if b is None:
                    continue
                have = {(e.field, e.source_url) for e in store.evidence(b.id)}
                for h in about:
                    if (f"signal:{kind}", h["link"]) in have:
                        continue
                    when = parse_date(h.get("date"), today)
                    store.add_evidence(b.id, Evidence(field=f"signal:{kind}", value=h["title"], source_url=h["link"],
                                                      quote=h.get("snippet", ""),
                                                      date=when.isoformat() if when else None))
                    have.add((f"signal:{kind}", h["link"]))
    return created
