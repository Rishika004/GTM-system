"""Command line: bdagent doctor | ui | accounts | approve | sheet | excel | followup | replies | booked | stats | instantly | suppress."""
from __future__ import annotations

import sys
from pathlib import Path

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
    search: str = typer.Option(None, help="A search saved by the web app's New search form (JSON)"),
    seeds: str = typer.Option(None, help="Reviewed seed list, e.g. seeds/buyers.csv (name,domain)"),
    resume: str = typer.Option(None, help="Run id to continue after a failure"),
    offline: bool = typer.Option(False, help="Use only cached pages, searches and LLM answers"),
) -> None:
    """Find, check and rank accounts for one lane, then write briefs and drafts (nothing is sent)."""
    from .accounts import pipeline as ap
    from .lanes import LANES
    from .llm import ConfigError
    from .pipeline import StageError

    form = None
    if search:
        import json

        from pydantic import ValidationError

        from .search_form import SearchForm

        try:
            form = SearchForm(**json.loads(Path(search).read_text(encoding="utf-8")))
        except (OSError, ValueError, ValidationError) as exc:
            msgs = [e["msg"].removeprefix("Value error, ") for e in exc.errors()] if isinstance(exc, ValidationError) else [str(exc)]
            console.print(f"[red]The search cannot run: {'; '.join(msgs)}[/]")
            raise typer.Exit(1)
        lane, target = form.lane, form.target
    if not resume and lane not in LANES:
        console.print("[red]--lane must be buyers, investors or partners.[/]")
        raise typer.Exit(1)
    try:
        run = ap.run_accounts(lane, target, _settings(), load_config(), seeds_path=seeds, resume=resume,
                              offline=offline, echo=console.print, **({"search": form} if form else {}))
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
def excel(
    runs: str = typer.Option(..., help="Comma-separated run ids, one per lane: ID1,ID2,ID3"),
    out: str = typer.Option("output/gtm-system.xlsx", help="Where to write the Excel file"),
) -> None:
    """Write every lane, the funnel, evidence and drafts to one Excel file (no Google account needed)."""
    from .db import Store
    from .sheet import write_accounts_xlsx

    store = Store(_settings().db_path)
    chosen = [store.get_run(r.strip()) for r in runs.split(",") if r.strip()]
    if any(r is None for r in chosen):
        console.print("[red]Unknown run id.[/]")
        raise typer.Exit(1)
    console.print(f"Wrote {write_accounts_xlsx(chosen, store, out)}")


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
    llm = None
    try:  # replies are sorted and answered by the LLM; without a key they are only detected
        from .llm import get_llm

        llm = get_llm(settings)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[yellow]Replies will not be sorted ({exc}).[/]")
    with httpx.Client(follow_redirects=True) as client:
        out = run_followup(store, settings, load_config(), live=live, simulate_days=simulate_days, client=client,
                           echo=console.print, run=run, llm=llm)
    console.print(out)


@app.command()
def approve(
    run_id: str = typer.Option(..., "--run", help="Run id of one lane"),
    file: str = typer.Option(None, help="accounts.csv or the Excel file, with 'Checked by you' filled in"),
    tab: str = typer.Option(None, help="Excel tab (default: the run's lane, e.g. Buyers)"),
    ranks: str = typer.Option(None, help="Or list ranks directly: 1,2,5"),
    reply: str = typer.Option(None, help="Approve one answer to a reply, by its id (see `bdagent replies`)"),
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
    if reply:
        m = next((m for m in store.messages(run.id) if m.id == reply and m.kind == "reply"), None)
        if m is None:
            console.print(f"[red]No reply draft {reply} in run {run.id}.[/]")
            raise typer.Exit(1)
        m.approved = True
        store.update_message(m)
        console.print(f"Approved reply {reply}. Nothing was sent: run `bdagent followup --run {run.id}` to send it.")
        return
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
def replies(run_id: str = typer.Option(..., "--run", help="Run id")) -> None:
    """Who replied, what kind of reply it was, and the answer drafted for each (approve with --reply ID)."""
    from .db import Store

    store = Store(_settings().db_path)
    run = store.get_run(run_id)
    if run is None:
        console.print(f"[red]No run {run_id}.[/]")
        raise typer.Exit(1)
    t = Table(title=f"Replies: run {run.id}")
    for col in ("Account", "Kind", "What they said", "Answer draft id", "Approved", "Sent"):
        t.add_column(col, overflow="fold")
    drafts = [m for m in store.messages(run.id) if m.kind == "reply"]
    for b in store.businesses(run.id):
        for e in (e for e in store.events(b.id) if e.type == "reply_sorted"):
            mine = [m for m in drafts if m.business_id == b.id]
            m = mine[0] if mine else None
            t.add_row(b.name, e.payload.get("kind", ""), e.payload.get("summary", ""), m.id if m else "-",
                      "yes" if m and m.approved else "no", "yes" if m and m.sent_at else "no")
    console.print(t)
    for m in drafts:
        console.print(f"\n[bold]{m.id}[/] ({m.channel})\n{m.body}")


@app.command()
def booked(
    run_id: str = typer.Option(..., "--run", help="Run id"),
    account: str = typer.Option(..., help="Account name as it appears in the sheet"),
) -> None:
    """Mark a meeting booked by hand (Gmail calendar emails are detected automatically by `followup`)."""
    from .db import Store
    from .replies import mark_booked

    store = Store(_settings().db_path)
    run = store.get_run(run_id)
    name = mark_booked(run, store, account) if run else None
    if not name:
        console.print(f"[red]No account named {account!r} in run {run_id}.[/]")
        raise typer.Exit(1)
    console.print(f"Meeting booked with {name}.")


@app.command()
def instantly(
    run_id: str = typer.Option(..., "--run", help="Run id"),
    out: str = typer.Option(None, help="Folder for instantly-leads.csv (default: output/<run id>)"),
    push: bool = typer.Option(False, help="Also upload through Instantly's API (one test lead unless --live)"),
    live: bool = typer.Option(False, help="Upload the real leads (needs typed confirmation)"),
) -> None:
    """Export approved sequences as an Instantly import file, and optionally upload them to a campaign."""
    import httpx

    from .db import Store
    from .export.instantly import UPLOAD_CONFIRMATION, InstantlyRefused, instantly_rows, push_leads, write_instantly

    settings = _settings()
    store = Store(settings.db_path)
    run = store.get_run(run_id)
    if run is None:
        console.print(f"[red]No run {run_id}.[/]")
        raise typer.Exit(1)
    path = write_instantly(run, store, out or f"output/{run.id}")
    rows = instantly_rows(run, store)
    console.print(f"Wrote {len(rows)} lead(s) to {path} (approved sequences, people with an email only). "
                  "Campaign steps: instantly-sequence.txt in the same folder.")
    if not push:
        return
    confirmation = typer.prompt(f'Type "{UPLOAD_CONFIRMATION}" to upload real leads', default="") if live else None
    try:
        with httpx.Client() as client:
            n = push_leads(rows, settings, client, live=live, confirmation=confirmation)
    except InstantlyRefused as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1)
    console.print(f"Uploaded {n} lead(s) to the Instantly campaign" + ("" if live else " (one test lead, your address)")
                  + ". The campaign sends only when you start it in Instantly.")


@app.command()
def ui(port: int = typer.Option(8510, help="Port on this computer")) -> None:
    """Open the local web app (http://127.0.0.1:PORT). It only listens on this computer and never sends live."""
    import uvicorn

    from .web.app import create_app

    settings = _settings()
    if not settings.ui_password:
        console.print("[red]Set UI_PASSWORD in .env first: the app asks for it before showing anything.[/]")
        raise typer.Exit(1)
    console.print(f"Open http://127.0.0.1:{port} (Ctrl+C to stop)")
    uvicorn.run(create_app(settings), host="127.0.0.1", port=port, log_level="warning")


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




