"""Command line: bdagent doctor | accounts | approve | sheet | excel | followup | replies | booked | stats | instantly | suppress."""
from __future__ import annotations

import sys

import typer
from rich.console import Console
from rich.table import Table

from .doctor import doctor as doctor_rows
from .settings import Settings, load_config

for _stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    if hasattr(_stream, "reconfigure") and (_stream.encoding or "").lower() != "utf-8":
        _stream.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(add_completion=False, help="Find, check and rank accounts, then draft outreach (safe mode by default).")
console = Console()


def _settings() -> Settings:
    return Settings()


@app.command()
def doctor() -> None:
    """Show which features work with the keys you have, and how to fix the rest."""
    t = Table(title="bdagent doctor")
    for col in ("Tier", "Capability", "OK", "How to fix"):
        t.add_column(col, overflow="fold")
    for tier, cap, ok, fix in doctor_rows(_settings()):
        t.add_row(tier, cap, "[green]yes[/]" if ok else "[red]no[/]", "" if ok else fix)
    console.print(t)
    console.print("Tier 0 (LLM + Serper) is all you need for the ranked, checked list.")


@app.command()
def accounts(
    lane: str = typer.Option(None, help="buyers, investors or partners"),
    target: int = typer.Option(15, help="How many ranked accounts to return"),
    seeds: str = typer.Option(None, help="Reviewed seed list, e.g. seeds/buyers.csv (name,domain)"),
    resume: str = typer.Option(None, help="Run id to continue after a failure"),
    offline: bool = typer.Option(False, help="Use only cached pages, searches and LLM answers"),
) -> None:
    """Find, check and rank accounts for one Curiosity lane, then write briefs and drafts (nothing is sent)."""
    from .accounts import pipeline as ap
    from .lanes import LANES
    from .llm import ConfigError
    from .pipeline import StageError

    if not resume and lane not in LANES:
        console.print("[red]--lane must be buyers, investors or partners.[/]")
        raise typer.Exit(1)
    try:
        run = ap.run_accounts(lane, target, _settings(), load_config(), seeds_path=seeds, resume=resume,
                              offline=offline, echo=console.print)
    except StageError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1)
    except (ConfigError, KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1)
    console.print(f"Done: run {run.id}. Drafts only; nothing was sent. Publish with: bdagent sheet --runs {run.id}")


@app.command()
def sheet(runs: str = typer.Option(..., help="Comma-separated run ids, one per lane: ID1,ID2,ID3")) -> None:
    """Publish account runs to one Google Sheet (a tab per lane, plus Evidence, Needs review, Rejected, Drafts)."""
    from .db import Store
    from .sheet import publish_accounts_sheet

    settings = _settings()
    store = Store(settings.db_path)
    found = []
    for rid in [r.strip() for r in runs.split(",") if r.strip()]:
        try:
            found.append(store.get_run(rid))
        except (KeyError, ValueError, TypeError):
            console.print(f"[red]No run with id {rid}.[/]")
            raise typer.Exit(1)
    console.print(f"Sheet: {publish_accounts_sheet(found, store, settings)}")


@app.command()
def followup(
    simulate_days: int = typer.Option(0, help="Pretend this many days have passed (for demos)"),
    live: bool = typer.Option(False, help="Send to real businesses (needs typed confirmation)"),
    run_id: str = typer.Option(None, "--run", help="Run id (default: latest)"),
) -> None:
    """Check replies, stop finished sequences, send follow-ups that are due."""
    import httpx

    from .db import Store
    from .followup import run_followup
    from .safety import LIVE_CONFIRMATION, LiveSendRefused, check_live_allowed

    settings = _settings()
    if live:
        confirmation = typer.prompt(f'Type "{LIVE_CONFIRMATION}" to send to real businesses', default="")
        try:
            check_live_allowed(settings, confirmation)
        except LiveSendRefused as exc:
            console.print(f"[red]{exc}[/]")
            raise typer.Exit(1)
    store = Store(settings.db_path)
    run = store.get_run(run_id) if run_id else None
    with httpx.Client(follow_redirects=True) as client:
        out = run_followup(store, settings, load_config(), live=live, simulate_days=simulate_days, client=client,
                           echo=console.print, run=run)
    console.print(out)


@app.command()
def approve(
    run_id: str = typer.Option(..., "--run", help="Run id of one lane"),
    file: str = typer.Option(None, help="accounts.csv or the Excel file, with 'Checked by you' filled in"),
    tab: str = typer.Option(None, help="Excel tab (default: the run's lane, e.g. Buyers)"),
    ranks: str = typer.Option(None, help="Or list ranks directly: 1,2,5"),
) -> None:
    """Approve the whole sequence of the accounts you checked. Nothing is sent until `bdagent followup`."""
    from .accounts.sequence import approve_accounts, checked_ranks
    from .db import Store
    from .sheet import LANE_TABS, _lane

    settings = _settings()
    store = Store(settings.db_path)
    run = store.get_run(run_id)
    if run is None:
        console.print(f"[red]No run {run_id}.[/]")
        raise typer.Exit(1)
    if ranks:
        chosen = {int(x) for x in ranks.split(",") if x.strip()}
    elif file:
        chosen = checked_ranks(file, tab=tab or LANE_TABS.get(_lane(run)))
    else:
        console.print("[red]Give --file (with 'Checked by you' filled in) or --ranks.[/]")
        raise typer.Exit(1)
    n = approve_accounts(run, store, chosen)
    console.print(f"Approved the sequences of {n} account(s) (ranks {sorted(chosen)}). Nothing was sent: "
                  f"run `bdagent followup --run {run.id}` to send in safe mode.")


@app.command()
def stats(
    run_id: str = typer.Option(None, "--run", help="Run id (default: latest)"),
    pull_checks: bool = typer.Option(False, help="Read 'Checked by you' / 'Edited by hand' from the Google Sheet"),
) -> None:
    """Cost, time and accuracy numbers for a run."""
    from .db import Store
    from .sheet import read_checks
    from .stats import compute_stats

    settings = _settings()
    store = Store(settings.db_path)
    run = store.get_run(run_id) if run_id else store.latest_run()
    if run is None:
        console.print("No runs yet. Start with: bdagent accounts --lane buyers")
        raise typer.Exit(1)
    checks = None
    if pull_checks:
        url = run.counters.get("sheet_url")
        if not url:
            console.print("[red]This run has no Google Sheet; publish one first.[/]")
            raise typer.Exit(1)
        checks = read_checks(url, settings)
    st = compute_stats(run, store, checks, load_config().prices)
    t = Table(title=f"Run {run.id}: {run.industry} / {run.city}")
    t.add_column("Metric")
    t.add_column("Value", overflow="fold")
    for k, v in st.items():
        t.add_row(k, "-" if v is None else str(v))
    console.print(t)
    console.print("cost_usd = calls and tokens this run used × paid rates (prices in bdagent/stats.py), not a bill. "
                  "On free tiers (Gemini free key, Serper sign-up searches, TheirStack free plan) the "
                  "actual charge is usually $0.")


@app.command()
def suppress(value: str = typer.Argument(..., help="Email, LinkedIn URL or phone that asked not to be contacted")) -> None:
    """Never contact this address or number again."""
    from .db import Store

    Store(_settings().db_path).suppress(value, "manual")
    console.print(f"Suppressed: {value.lower()}")


if __name__ == "__main__":
    app()




