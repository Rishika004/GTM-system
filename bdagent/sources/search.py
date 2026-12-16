"""Google search through Serper.dev (2,500 free queries)."""
from __future__ import annotations

import threading
import time

import httpx


class QuotaError(Exception):
    """A search provider refused for credits or quota."""


SERPER_URL = "https://google.serper.dev/search"
SERPER_NEWS_URL = "https://google.serper.dev/news"
RATE_LIMIT_WAITS = (1, 2, 4)  # seconds to wait after a 429 before trying again
_sleep = time.sleep


class Pacer:
    """Spaces calls from all threads so they stay under a per-second limit (Serper free plan: 5 a second)."""

    def __init__(self, per_second: float, *, clock=time.monotonic, sleep=time.sleep):
        self.gap, self.clock, self.sleep = 1.0 / per_second, clock, sleep
        self.next_slot: float | None = None
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:  # reserve the next free slot, then sleep outside the lock
            now = self.clock()
            start = now if self.next_slot is None else max(now, self.next_slot)
            self.next_slot = start + self.gap
        if start > now:
            self.sleep(start - now)


_pacer = Pacer(per_second=4)  # one under the limit, to leave room for clock jitter


def serper(query: str, api_key: str, client: httpx.Client, num: int = 10, *, gl: str = "us",
           kind: str = "search") -> list[dict]:
    """Return results as {title, link, snippet} (news results also carry Serper's raw `date`, "" if none).

    `gl` is the country Google searches from ("us" or "in"). A 429 is usually the per-second limit, not an
    empty account, so it is retried after a pause; only a 429 that persists is raised (and reported as a
    quota problem by cached_serper).
    """
    url = SERPER_NEWS_URL if kind == "news" else SERPER_URL
    for wait in (*RATE_LIMIT_WAITS, None):
        _pacer.wait()
        r = client.post(url, json={"q": query, "num": num, "gl": gl},
                        headers={"X-API-KEY": api_key}, timeout=20)
        if r.status_code != 429 or wait is None:
            break
        _sleep(wait)
    r.raise_for_status()
    if kind == "news":
        return [{"title": o.get("title", ""), "link": o.get("link", ""), "snippet": o.get("snippet", ""),
                 "date": o.get("date", "") or ""} for o in r.json().get("news", [])]
    return [{"title": o.get("title", ""), "link": o.get("link", ""), "snippet": o.get("snippet", "")}
            for o in r.json().get("organic", [])]


def cached_serper(query: str, api_key: str | None, client, store, *, offline: bool = False,
                  run_id: str | None = None, gl: str = "us", kind: str = "search",
                  max_calls: int | None = None) -> list[dict]:
    """serper() with results kept in the page cache, so offline replays see the same answers.

    With `max_calls`, a run that has already spent that many searches raises QuotaError instead of searching.
    """
    import json

    key = f"serper:{kind}:{gl}:{query}"
    hit = store.page(key)
    if hit is not None:
        return json.loads(hit)
    if offline or not api_key:
        return []
    if max_calls is not None and run_id:
        run = store.get_run(run_id)
        if run is not None and run.counters.get("serper_calls", 0) >= max_calls:
            raise QuotaError(f"This run used its {max_calls} Serper searches (serper_max_calls in config.yaml)")
    try:
        res = serper(query, api_key, client, gl=gl, kind=kind)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 402, 403, 429):
            raise QuotaError(f"Serper refused the search ({exc.response.status_code}): check credits/key") from exc
        raise
    store.cache_page(key, json.dumps(res))
    if run_id:
        store.bump_counter(run_id, "serper_calls")
    return res
