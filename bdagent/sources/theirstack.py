"""TheirStack job search: a company's recent job posts for the lane's titles, as checkable hiring signals."""
from __future__ import annotations

import json
import re

import httpx

from ..models import Evidence
from .search import QuotaError

THEIRSTACK_URL = "https://api.theirstack.com/v1/jobs/search"
QUOTE_WORDS = 30


def _quote(description: str, titles: list[str], job_title: str) -> str:
    """The first 30 words of the description, starting at the first sentence that names a title word."""
    words = description.split()
    keys = {w.lower() for t in [*titles, job_title] for w in re.findall(r"[A-Za-z0-9]{3,}", t)}
    start = 0
    for i, w in enumerate(words):
        if re.sub(r"[^a-z0-9]", "", w.lower()) in keys:
            start = i
            while start > 0 and not words[start - 1].endswith((".", "!", "?")):
                start -= 1
            break
    return " ".join(words[start:start + QUOTE_WORDS])


def job_signals(domain: str, titles: list[str], api_key: str | None, client, store, *, since_days: int = 365,
                offline: bool = False, run_id: str | None = None, max_credits: int | None = None,
                kind: str = "hiring") -> list[Evidence]:
    """Jobs posted by `domain` whose title matches `titles`. [] without a key: the caller searches job boards."""
    key = f"theirstack:{domain}:{since_days}:{'|'.join(titles)}"
    hit = store.page(key)
    if hit is not None:
        jobs = json.loads(hit)
    elif offline or not api_key:
        return []
    else:
        if max_credits is not None and run_id:
            run = store.get_run(run_id)
            if run is not None and run.counters.get("theirstack_credits", 0) >= max_credits:
                raise QuotaError(f"This run used its {max_credits} TheirStack credits (theirstack_max_credits)")
        body = {"company_domain_or": [domain], "job_title_or": titles, "posted_at_max_age_days": since_days,
                "limit": 10, "page": 0}
        r = client.post(THEIRSTACK_URL, json=body, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
        if r.status_code in (401, 402, 403, 429):
            raise QuotaError(f"TheirStack refused the search ({r.status_code}): check credits/key")
        r.raise_for_status()
        jobs = [{k: j.get(k) for k in ("job_title", "url", "date_posted", "description")}
                for j in r.json().get("data", [])]
        store.cache_page(key, json.dumps(jobs))
        if run_id:
            store.bump_counter(run_id, "theirstack_credits", len(jobs))
    out: list[Evidence] = []
    for j in jobs:
        url, title = j.get("url") or "", j.get("job_title") or ""
        text = " ".join((j.get("description") or "").split())
        if not url or not title or not text:
            continue
        store.cache_page(url, f"{title}. {text}")
        out.append(Evidence(field=f"signal:{kind}", value=title, source_url=url,
                            quote=_quote(text, titles, title), date=j.get("date_posted")))
    return out
