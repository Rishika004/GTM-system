"""Account mode end to end: discover -> read -> people -> check -> rank -> draft, resumable after any failure."""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import httpx

from ..cache import CachedLLM
from ..db import Store
from ..lanes import RUN_PREFIX, lane_of, load_lane
from ..search_form import SearchForm, build_lane, lane_for_run, parse_known, save_search
from ..llm import get_llm
from ..pipeline import RECOVERABLE, StageError, _failing_business, _url_of
from ..sources.search import QuotaError
from .check import check_accounts
from .discover import discover_accounts, load_seeds
from .draft import draft_all_accounts
from .people import find_people
from .rank import rank_accounts
from .read import read_all
from .sequence import draft_all_sequences


def run_accounts(lane_name: str, target: int, settings, config, *, seeds_path: str | None = None,
                 resume: str | None = None, offline: bool = False, today: date | None = None, llm=None,
                 client=None, store=None, out_dir: str = "output", echo=print, search=None):
    from ..sheet import write_accounts_csv

    store = store or Store(settings.db_path)
    if resume:
        run = store.get_run(resume)
        lane_name = lane_of(run.industry) or lane_name
        lane = lane_for_run(run, out_dir) or load_lane(lane_name)
        search = SearchForm(**run.counters["search"]) if run.counters.get("search") else None
    else:
        lane = build_lane(search) if search else load_lane(lane_name)
    if not resume:
        run = store.create_run(f"{RUN_PREFIX}{lane.name}", lane.region)
        if search:
            save_search(run, store, search, lane, out_dir)
        store.set_counter(run.id, "today", (today or date.today()).isoformat())
        echo(f"Run {run.id} started ({lane.name}). If anything stops it: bdagent accounts --resume {run.id}")
    run_today = date.fromisoformat(store.get_run(run.id).counters.get("today") or date.today().isoformat())
    retry = f"bdagent accounts --resume {run.id}" + (" --offline" if offline else "")

    raw_llm = llm
    if raw_llm is None and not offline:
        raw_llm = get_llm(settings)
        if config.llm_requests_per_minute:
            from ..llm import Throttled

            raw_llm = Throttled(raw_llm, config.llm_requests_per_minute)
    cllm = CachedLLM(raw_llm, store, offline=offline)
    own_client = client is None
    client = client or httpx.Client(follow_redirects=True)
    errors = (*RECOVERABLE, QuotaError)

    def stage(name: str, fn):
        t0 = time.monotonic()
        store.set_counter(run.id, "stage", name)
        try:
            return fn()
        except errors as exc:
            raise StageError(name, str(exc) or type(exc).__name__, _failing_business(store, run.id, name),
                             _url_of(exc), retry) from exc
        finally:
            store.bump_counter(run.id, f"seconds_{name}", round(time.monotonic() - t0, 2))

    try:
        if not store.get_run(run.id).counters.get("discovered"):
            seeds: list[tuple[str, str]] = []
            if seeds_path:
                seeds, bad = load_seeds(seeds_path)
                for msg in bad:
                    echo(f"Seed list: skipped {msg}")
            if search and search.known_companies:
                known, bad = parse_known(search.known_companies)
                seeds += [k for k in known if k[1] not in {d for _, d in seeds}]
                for msg in bad:
                    echo(f"Known companies: skipped {msg}")
            n = stage("discover", lambda: discover_accounts(run, lane, store, settings, client, seeds=seeds,
                                                            llm=cllm, today=run_today, offline=offline,
                                                            max_calls=config.serper_max_calls, echo=echo))
            store.set_counter(run.id, "discovered", 1)
            echo(f"Found {n} accounts.")
        else:
            stage("discover", lambda: None)
        stage("read", lambda: read_all(run, lane, store, client, cllm, offline=offline, workers=config.workers,
                                       settings=settings, theirstack_max_credits=config.theirstack_max_credits,
                                       max_calls=config.serper_max_calls))
        stage("people", lambda: find_people(run, lane, store, settings, client, offline=offline,
                                            workers=config.workers, max_calls=config.serper_max_calls))
        counts = stage("check", lambda: check_accounts(run, lane, store, settings, client, today=run_today,
                                                       threshold=config.verify_threshold, offline=offline))
        echo(f"Checked: {counts}")
        ranked = stage("rank", lambda: rank_accounts(run, lane, store, today=run_today, target=target))
        folder = Path(out_dir) / run.id
        write_accounts_csv(run, store, Path(out_dir))
        stage("draft", lambda: draft_all_accounts(run, lane, store, settings, cllm, folder,
                                                  workers=config.workers, target=target))
        stage("sequence", lambda: draft_all_sequences(run, lane, store, settings, cllm, workers=config.workers))
        write_accounts_csv(run, store, Path(out_dir))
        store.set_counter(run.id, "stage", "done")
        echo(f"Ranked {len(ranked)} accounts. Results: {folder}")
    finally:
        if own_client:
            client.close()
    return store.get_run(run.id)
