"""The web app's New search form. Its choices narrow one lane profile (buyers, investors or partners); the
narrowed profile is saved next to the run, so a stopped search continues with the same settings."""
from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, field_validator

from .lanes import LANES, Lane, load_lane

REGIONS = {"United States": "us", "India": "in"}  # the search tool is set up for these two countries
TARGETS = (5, 10, 15, 25)


class SearchForm(BaseModel):
    lane: str
    name: str = ""
    region: str
    account_types: list[str]
    signals: list[str]
    roles: list[str]
    extra_words: str = ""
    target: int = 10
    known_companies: str = ""
    job: str = ""  # the web app's job id, so it can find the run this search started

    @field_validator("lane")
    @classmethod
    def _lane(cls, v: str) -> str:
        if v not in LANES:
            raise ValueError("Choose buyers, investors or partners.")
        return v

    @field_validator("region")
    @classmethod
    def _region(cls, v: str) -> str:
        if v not in REGIONS:
            raise ValueError("Where must be United States or India.")
        return v

    @field_validator("target")
    @classmethod
    def _target(cls, v: int) -> int:
        if v not in TARGETS:
            raise ValueError("How many must be 5, 10, 15 or 25.")
        return v


def form_options(lane_name: str) -> dict:
    lane = load_lane(lane_name)
    return {"lane": lane.name, "region": lane.region if lane.region in REGIONS else "United States",
            "regions": list(REGIONS), "account_types": list(lane.fit_tiers), "signals": list(lane.signal_queries),
            "roles": list(lane.roles), "targets": list(TARGETS)}


def _pick(chosen: list[str], allowed, what: str) -> list[str]:
    if not chosen:
        raise ValueError(f"Choose at least one {what}.")
    unknown = [c for c in chosen if c not in allowed]
    if unknown:
        raise ValueError(f"Unknown {what}: {', '.join(unknown)}.")
    return [a for a in allowed if a in chosen]  # keep the profile's order


def build_lane(form: SearchForm) -> Lane:
    base = load_lane(form.lane)
    types = _pick(form.account_types, base.fit_tiers, "account type")
    signals = _pick(form.signals, base.signal_queries, "signal")
    roles = _pick(form.roles, base.roles, "person to reach")
    extra = " ".join(form.extra_words.split())
    queries = {k: [f"{q} {extra}" if extra else q for q in base.signal_queries[k]] for k in signals}
    components = {}
    for key, comp in base.components.items():
        if comp.kind == "signals":
            comp = comp.model_copy(update={"signals": [s for s in comp.signals if s in signals] or signals})
        components[key] = comp
    data = base.model_dump()
    data.update(region=form.region, gl=REGIONS[form.region], fit_tiers={t: base.fit_tiers[t] for t in types},
                signal_queries=queries, roles={r: base.roles[r] for r in roles},
                angle={r: base.angle[r] for r in roles if r in base.angle},
                lane_words=[*base.lane_words, *([extra] if extra else [])],
                components={k: c.model_dump() for k, c in components.items()})
    return Lane.model_validate(data)


def parse_known(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    seeds, bad = [], []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        name, _, dom = line.partition(",")
        dom = re.sub(r"^https?://(www\.)?", "", dom.strip().lower()).strip("/")
        if not name.strip() or "." not in dom:
            bad.append(f"line {i}: write it as 'name, domain'")
            continue
        seeds.append((name.strip(), dom))
    return seeds, bad


def estimate_searches(lane: Lane, target: int) -> int:
    """About how many Serper searches a run uses: the signal searches, then reading and finding people for
    roughly twice the target in candidates (only some pass every check)."""
    queries = sum(len(q) for q in lane.signal_queries.values())
    return queries + 2 * target * (2 + len(lane.roles))


def save_search(run, store, form: SearchForm, lane: Lane, out_dir: Path | str) -> None:
    store.set_counter(run.id, "search", form.model_dump())
    folder = Path(out_dir) / run.id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "search.json").write_text(json.dumps(form.model_dump(), indent=2), encoding="utf-8")


def lane_for_run(run, out_dir: Path | str = "output") -> Lane | None:
    """The narrowed profile of a run started from the form; None for a run started with a plain lane."""
    data = run.counters.get("search")
    if not data:
        f = Path(out_dir) / run.id / "search.json"
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    return build_lane(SearchForm(**data)) if data else None
