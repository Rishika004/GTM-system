"""Read each account: its own site (home plus three useful pages) and the articles its signals came from.

Every fact the LLM returns must carry the page it came from and an exact quote. Facts that point at a
page we did not fetch, or use a field this lane does not allow, are thrown away here; the check stage
then tests each quote against the page.
"""
from __future__ import annotations

import re

from pydantic import BaseModel

from ..domains import domain_of
from ..lanes import Lane
from ..models import Business, Evidence
from ..parallel import run_parallel
from ..sources.search import cached_serper
from ..sources.theirstack import job_signals
from ..sources.web import cached_links, fetch_page
from ..verify import quote_supported

BASE_FIELDS = {"about", "person", "email", "legal_name"}
MIN_READABLE = 200
MAX_PAGE_CHARS = 6000
MAX_ARTICLES = 4
LINK_RANK = [r"about|company|who-we-are", r"news|press|blog|media", r"career|jobs", r"team|leadership|management|founder"]

SYSTEM = """You extract facts about one company from the web pages given to you.
Rules:
- Use ONLY the text of the pages below. Never use outside knowledge. Never guess.
- For every fact, copy an exact quote (5-30 words) from the page that states it, and give that page's URL as
  source_url. If the page states when it happened, give date as YYYY-MM-DD (YYYY-MM-01 if only the month).
- Allowed fields are listed in the prompt. person is "Name | Title", only real named people at this company.
  about is one plain sentence on what the company does. signal:<kind> is an event of that kind, value a short
  headline (for example "$50M Series B" or "40 MW campus in Chennai").
- If a fact is not on the pages, leave it out. An empty list is a good answer.
- lane_fit: which ONE of the account types in the prompt this company is, with lane_fit_quote: an exact quote
  (5-30 words) from a page that shows it. Answer "none" only if the pages show it is clearly not any of these
  (for example it sells accounting software), with the quote that shows what it really does. If you cannot
  tell, leave both empty."""


class AccountFacts(BaseModel):
    facts: list[Evidence]
    lane_fit: str = ""
    lane_fit_quote: str = ""


def _ranked_links(home: str, store) -> list[str]:
    links = cached_links(home, store)
    picked: list[str] = []
    for pattern in LINK_RANK:
        for u in links:
            if u not in picked and re.search(pattern, u.split("//", 1)[-1].split("/", 1)[-1], re.I):
                picked.append(u)
    return picked[:3]


def _pages(b: Business, store, client, *, offline, run_id) -> dict[str, str]:
    pages: dict[str, str] = {}
    if b.website:
        home = fetch_page(b.website, store, client, offline=offline, run_id=run_id)
        pages[b.website] = home
        for u in _ranked_links(b.website, store):
            text = fetch_page(u, store, client, offline=offline, run_id=run_id)
            if text:
                pages[u] = text
    own = domain_of(b.website)
    articles = [e.source_url for e in store.evidence(b.id)
                if e.field.startswith("signal:") and domain_of(e.source_url) != own]
    for u in list(dict.fromkeys(articles))[:MAX_ARTICLES]:
        text = fetch_page(u, store, client, offline=offline, run_id=run_id)
        if text:
            pages[u] = text
    return pages


def read_account(b: Business, lane: Lane, store, client, llm, *, offline: bool = False,
                 run_id: str | None = None) -> AccountFacts:
    pages = _pages(b, store, client, offline=offline, run_id=run_id)
    allowed = BASE_FIELDS | {f"signal:{k}" for k in lane.signal_kinds}
    readable = {u: t for u, t in pages.items() if t}
    if not readable:
        return AccountFacts(facts=[])
    body = "\n\n".join(f"=== PAGE {u} ===\n{t[:MAX_PAGE_CHARS]}" for u, t in readable.items())
    prompt = (f"Company: {b.name} ({b.website}). Lane: {lane.name}.\n"
              f"Account types for lane_fit: {'; '.join(lane.fit_tiers)}.\n"
              f"Allowed fields: {', '.join(sorted(allowed))}.\n\n{body}")
    out: AccountFacts = llm.json(SYSTEM, prompt, AccountFacts)
    keep = [f.model_copy(update={"verified": False}) for f in out.facts
            if f.source_url in readable and f.field in allowed and f.value.strip() and f.quote.strip()]
    quote_ok = bool(out.lane_fit_quote.strip()) and any(quote_supported(out.lane_fit_quote, t)
                                                         for t in readable.values())
    return AccountFacts(facts=keep, lane_fit=out.lane_fit.strip().lower() if quote_ok else "",
                        lane_fit_quote=out.lane_fit_quote.strip() if quote_ok else "")


def _hiring(b: Business, lane: Lane, store, client, settings, *, offline, run_id, max_credits=None,
            max_calls=None) -> list[Evidence]:
    """The lane's hiring signal: job posts for its titles, from TheirStack when there is a key, else a Serper
    job-board search."""
    kind = lane.hiring_signal
    titles = lane.signal_queries.get(kind) if kind else None
    dom = domain_of(b.website)
    if not titles or not dom or settings is None:
        return []
    ev = job_signals(dom, titles, settings.theirstack_api_key, client, store, offline=offline, run_id=run_id,
                     max_credits=max_credits, kind=kind)
    if ev or settings.theirstack_api_key:
        return ev
    q = f'"{b.name}" ({" OR ".join(chr(34) + t + chr(34) for t in titles)}) (site:greenhouse.io OR site:lever.co OR site:ashbyhq.com)'
    hits = cached_serper(q, settings.serper_api_key, client, store, offline=offline, run_id=run_id, gl=lane.gl,
                         max_calls=max_calls)
    out = []
    for h in hits[:3]:
        text = f"{h.get('title', '')}. {h.get('snippet', '')}"
        if not h.get("link") or not h.get("snippet") or b.name.lower() not in text.lower():
            continue
        if store.page(h["link"]) is None:
            store.cache_page(h["link"], text)  # the search result is the page we checked the quote against
        out.append(Evidence(field=f"signal:{kind}", value=h["title"], source_url=h["link"], quote=h["snippet"]))
    return out


def read_all(run, lane: Lane, store, client, llm, *, offline: bool = False, workers: int = 8, only=None,
             settings=None, theirstack_max_credits: int | None = None, max_calls: int | None = None) -> None:
    todo = [b for b in store.businesses(run.id)
            if "read" not in b.stage_done and b.status == "candidate" and (only is None or b.id in only)]

    def one(b: Business) -> None:
        home = fetch_page(b.website, store, client, offline=offline, run_id=run.id) if b.website else ""
        if len(home.strip()) < MIN_READABLE:
            b.status, b.reject_reason = "needs_review", "no readable website"
        else:
            out = read_account(b, lane, store, client, llm, offline=offline, run_id=run.id)
            hiring = _hiring(b, lane, store, client, settings, offline=offline, run_id=run.id,
                             max_credits=theirstack_max_credits, max_calls=max_calls)
            have = {(e.field, e.source_url, e.value) for e in store.evidence(b.id)}
            for f in [*out.facts, *hiring]:
                if (f.field, f.source_url, f.value) not in have:
                    store.add_evidence(b.id, f)
                    have.add((f.field, f.source_url, f.value))
            if out.lane_fit == "none":
                b.status = "rejected"
                b.reject_reason = f'site shows it is not a {lane.name} account: "{out.lane_fit_quote}"'
            elif out.lane_fit:
                b.sub_type = out.lane_fit
        b.stage_done = [*b.stage_done, "read"]
        store.upsert_business(b)

    run_parallel(one, todo, workers)
