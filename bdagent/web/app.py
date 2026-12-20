"""`bdagent ui`: a local web app over the same database. Sign in, start a search from the New search form, read
accounts, edit and approve drafts, answer replies, see the funnel. It binds to 127.0.0.1 only, and it can never
send live: the follow-up job it starts is always safe mode (every message goes to your TEST_* contacts).
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..db import Store
from ..funnel import FUNNEL_COLUMNS, funnel, funnel_rows
from ..lanes import LANES, lane_of
from ..models import Event
from ..outreach_text import OPT_OUT
from ..search_form import SearchForm, build_lane, estimate_searches, form_options, parse_known

STATIC = Path(__file__).parent / "static"
PROJECT = Path(__file__).resolve().parents[2]


def _launch(args: list[str], log: Path):
    log.parent.mkdir(parents=True, exist_ok=True)
    out = open(log, "w", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "COLUMNS": "120"}
    return subprocess.Popen([sys.executable, "-c", "from bdagent.cli import app; app()", *args], stdout=out,
                            stderr=subprocess.STDOUT, cwd=PROJECT, env=env)


async def _no_cache(request, call_next):
    """The page is tiny: always serve the current version (no stale JavaScript after an update)."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/excel"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _error(msg: str, code: int) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=code)


OPEN_API = ("/api/login", "/api/logout", "/api/me")


async def _signed_in(request, call_next):
    """Every API route but sign-in needs the session; the page and its files carry no data."""
    path = request.url.path
    if path.startswith("/api/") and path not in OPEN_API and not request.session.get("ok"):
        return _error("Sign in first.", 401)
    return await call_next(request)


def _form_errors(exc) -> str:
    from pydantic import ValidationError

    if isinstance(exc, ValidationError):
        return " ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors())
    return str(exc)


def create_app(settings, *, out_dir: Path | str = "output", launch=_launch) -> Starlette:
    store = Store(settings.db_path)
    out_dir = Path(out_dir)
    jobs: dict[str, dict] = {}

    def lane_runs():
        runs = sorted(store.runs(), key=lambda r: r.started_at, reverse=True)
        out = []
        for lane in LANES:
            mine = [r for r in runs if lane_of(r.industry) == lane]
            # the newest search with ranked accounts; a newer one that stopped early does not hide it
            r = next((r for r in mine if any(b.rank is not None for b in store.businesses(r.id))),
                     mine[0] if mine else None)
            if r:
                out.append((lane, r))
        return out

    def status_of(b, msgs, events) -> str:
        types = {e.type for e in events}
        seq = [m for m in msgs if m.kind == "sequence"]
        if "meeting_booked" in types:
            return "meeting booked"
        if "reply" in types:
            return "replied"
        if any(m.sent_at for m in seq):
            return "contacted"
        if any(m.approved for m in seq):
            return "approved"
        return "drafted" if seq else "no draft"

    async def page(request):
        return FileResponse(STATIC / "index.html")

    async def login(request):
        given = str((await request.json()).get("password") or "")
        want = settings.ui_password or ""
        if not want or not hmac.compare_digest(given.encode(), want.encode()):
            return _error("That password is not right.", 401)
        request.session["ok"] = True
        return JSONResponse({"signed_in": True})

    async def logout(request):
        request.session.clear()
        return JSONResponse({"signed_in": False})

    async def me(request):
        return JSONResponse({"signed_in": bool(request.session.get("ok"))})

    def job_state(j) -> str:
        h = j["handle"]
        code = h.poll() if hasattr(h, "poll") else None
        return "running" if code is None else ("finished" if code == 0 else "stopped")

    def log_tail(j, n=40) -> str:
        if not j["log"].exists():
            return ""
        return "\n".join(j["log"].read_text(encoding="utf-8", errors="replace").splitlines()[-n:])

    def job_for_run(run) -> dict | None:
        """The newest job of this app that works on this run (a search it started, or a continue)."""
        mine = [j for j in jobs.values() if j.get("run_id") == run.id
                or (j.get("search") and (run.counters.get("search") or {}).get("job") == j["id"])]
        return max(mine, key=lambda j: j["started"]) if mine else None

    def search_row(r) -> dict:
        s = r.counters.get("search") or {}
        lane = lane_of(r.industry)
        f = funnel(r, store)
        j = job_for_run(r)
        stage = r.counters.get("stage") or ("done" if f["Ranked"] else "")
        state = job_state(j) if j else ("finished" if stage == "done" or f["Ranked"] else "stopped")
        return {"run_id": r.id, "lane": lane, "name": s.get("name") or f"{lane.title()}, {r.city}",
                "region": r.city, "started_at": r.started_at.isoformat(), "target": s.get("target"),
                "stage": stage, "state": state, "found": f["Accounts found"], "checked": f["Passed every check"],
                "ranked": f["Ranked"], "drafted": f["Drafted"]}

    async def searches(request):
        runs = sorted((r for r in store.runs() if lane_of(r.industry)), key=lambda r: r.started_at, reverse=True)
        pending = [{"job": j["id"], "lane": j["search"]["lane"], "name": j["search"]["name"],
                    "started_at": j["started"], "state": job_state(j)}
                   for j in jobs.values() if j.get("search") and not any(
                       (r.counters.get("search") or {}).get("job") == j["id"] for r in runs)]
        return JSONResponse({"searches": [search_row(r) for r in runs], "starting": pending})

    async def search_options(request):
        lane = request.query_params.get("lane", "buyers")
        if lane not in LANES:
            return _error("Choose buyers, investors or partners.", 400)
        return JSONResponse(form_options(lane))

    def read_form(data) -> SearchForm:
        data = {k: v for k, v in data.items() if k != "job"}
        if "target" in data:
            data["target"] = int(data["target"])
        return SearchForm(**data)

    async def search_estimate(request):
        try:
            f = read_form(await request.json())
            return JSONResponse({"searches": estimate_searches(build_lane(f), f.target)})
        except (ValueError, TypeError) as exc:
            return _error(_form_errors(exc), 400)

    async def start_search(request):
        try:
            f = read_form(await request.json())
            build_lane(f)
        except (ValueError, TypeError) as exc:
            return _error(_form_errors(exc), 400)
        _, bad = parse_known(f.known_companies)
        if bad:
            return _error("Known companies: " + "; ".join(bad), 400)
        jid = uuid.uuid4().hex[:8]
        if not f.name.strip():
            f.name = f"{f.lane.title()}, {f.region}, {datetime.now().strftime('%d %b')}"
        f.job = jid
        path = out_dir / "searches" / f"{jid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(f.model_dump(), indent=2), encoding="utf-8")
        args = ["accounts", "--search", str(path)]
        log = out_dir / "jobs" / f"{jid}.log"
        jobs[jid] = {"id": jid, "args": args, "log": log, "handle": launch(args, log), "search": f.model_dump(),
                     "started": datetime.now(timezone.utc).isoformat()}
        return JSONResponse({"job": jid, "name": f.name})

    async def search_job(request):
        j = jobs.get(request.path_params["jid"])
        if j is None:
            return _error("No such search.", 404)
        run = next((r for r in store.runs() if (r.counters.get("search") or {}).get("job") == j["id"]), None)
        return JSONResponse({"run_id": run.id if run else None, "state": job_state(j), "log": log_tail(j, 15)})

    async def search_detail(request):
        try:
            r = store.get_run(request.path_params["run_id"])
        except KeyError:
            return _error("No such search.", 404)
        if not lane_of(r.industry):
            return _error("No such search.", 404)
        j = job_for_run(r)
        return JSONResponse({**search_row(r), "search": r.counters.get("search"), "log": log_tail(j, 15) if j else ""})

    async def lanes(request):
        return JSONResponse([{"lane": lane, "run_id": r.id, "started_at": r.started_at.isoformat(),
                              "funnel": funnel(r, store)} for lane, r in lane_runs()])

    async def accounts(request):
        run_id = request.path_params["run_id"]
        rows = []
        ranked = sorted((b for b in store.businesses(run_id) if b.rank is not None), key=lambda b: b.rank)
        for b in ranked:
            msgs, events = store.business_messages(b.id), store.events(b.id)
            cs = sorted(store.contacts(b.id), key=lambda c: c.role != "primary")
            p = cs[0] if cs else None
            rows.append({"id": b.id, "rank": b.rank, "name": b.name, "website": b.website or "",
                         "type": b.sub_type or "", "priority": b.priority or "", "score": round(b.score, 3),
                         "why": b.signals[:2], "primary": f"{p.name}, {p.title}" if p and p.title else (p.name if p else ""),
                         "people": len(cs), "status": status_of(b, msgs, events)})
        return JSONResponse(rows)

    async def review(request):
        run_id = request.path_params["run_id"]
        return JSONResponse([{"name": b.name, "website": b.website or "", "reason": b.reject_reason or ""}
                             for b in store.businesses(run_id) if b.status == "needs_review"])

    def find_business(bid):
        for r in store.runs():
            for b in store.businesses(r.id):
                if b.id == bid:
                    return b
        return None

    async def account(request):
        from ..accounts.brief import slug

        b = find_business(request.path_params["bid"])
        if b is None:
            return _error("No such account.", 404)
        brief_file = out_dir / b.run_id / "briefs" / f"{(b.rank or 0):02d}-{slug(b.name)}.md"
        msgs = store.business_messages(b.id)
        people = []
        for c in sorted(store.contacts(b.id), key=lambda c: c.role != "primary"):
            mine = sorted((m for m in msgs if m.contact_id == c.id),
                          key=lambda m: (m.kind == "reply", m.step, m.channel != "email"))
            people.append({"id": c.id, "name": c.name, "title": c.title or "", "role": c.role_key or c.role,
                           "primary": c.role == "primary", "linkedin_url": c.linkedin_url or "",
                           "email": c.email or "", "one_source": c.confidence == "single_source",
                           "title_current": c.title_current,
                           "messages": [{"id": m.id, "channel": m.channel, "step": m.step, "kind": m.kind,
                                         "subject": m.subject or "", "body": m.body, "approved": m.approved,
                                         "sent": bool(m.sent_at), "cancelled": m.cancelled} for m in mine]})
        return JSONResponse({
            "id": b.id, "run_id": b.run_id, "name": b.name, "website": b.website or "", "type": b.sub_type or "",
            "rank": b.rank, "priority": b.priority or "", "score": round(b.score, 3),
            "breakdown": b.score_breakdown, "signals": b.signals,
            "brief": brief_file.read_text(encoding="utf-8") if brief_file.exists() else "",
            "evidence": [{"field": e.field, "value": e.value, "quote": e.quote, "date": e.date or "",
                          "source_url": e.source_url, "verified": e.verified}
                         for e in store.evidence(b.id) if e.field != "person"],
            "people": people,
            "events": [{"type": e.type, "at": e.at.isoformat(), "payload": e.payload} for e in store.events(b.id)
                       if e.type in ("draft_dropped", "followups_dropped", "reply_draft_dropped", "meeting_booked",
                                     "sent", "reply", "edited_by_hand", "needs_booking_link")],
        })

    async def approve_account(request):
        b = find_business(request.path_params["bid"])
        if b is None:
            return _error("No such account.", 404)
        want = bool((await request.json()).get("approved"))
        n = 0
        for m in store.business_messages(b.id):
            if m.kind == "sequence" and not m.sent_at and not m.cancelled and m.approved != want:
                m.approved = want
                store.update_message(m)
                n += 1
        return JSONResponse({"changed": 1 if n else 0})

    def find_message(mid):
        for m in store.all_messages():
            if m.id == mid:
                return m
        return None

    async def edit_message(request):
        m = find_message(request.path_params["mid"])
        if m is None:
            return _error("No such message.", 404)
        if m.sent_at:
            return _error("Already sent; it cannot be edited.", 409)
        data = await request.json()
        body = (data.get("body") or "").strip()
        if not body:
            return _error("The message cannot be empty.", 400)
        if m.channel == "email" and m.kind == "sequence" and not body.endswith(OPT_OUT):
            body = f"{body}\n\n{OPT_OUT}"
        m.body = body
        if "subject" in data and m.channel == "email":
            m.subject = (data.get("subject") or "").strip()
        store.update_message(m)
        store.add_event(Event(message_id=m.id, business_id=m.business_id, type="edited_by_hand",
                              at=datetime.now(timezone.utc)))
        return JSONResponse({"ok": True, "body": m.body})

    async def approve_message(request):
        m = find_message(request.path_params["mid"])
        if m is None:
            return _error("No such message.", 404)
        if m.kind != "reply":
            return _error("Approve sequences by account; this is for answers to replies.", 400)
        if m.sent_at:
            return _error("Already sent.", 409)
        m.approved = bool((await request.json()).get("approved"))
        store.update_message(m)
        return JSONResponse({"ok": True})

    async def replies(request):
        run_id = request.path_params["run_id"]
        drafts = [m for m in store.messages(run_id) if m.kind == "reply"]
        out = []
        for b in store.businesses(run_id):
            events = store.events(b.id)
            texts = {e.message_id: e.payload.get("text") or "" for e in events if e.type == "reply"}
            people = {c.id: c.name for c in store.contacts(b.id)}
            for e in (e for e in events if e.type == "reply_sorted"):
                orig = e.payload.get("reply_message_id")
                d = next((m for m in drafts if m.business_id == b.id), None)
                contact = next((m.contact_id for m in store.business_messages(b.id) if m.id == orig), None)
                out.append({"account": b.name, "account_id": b.id, "person": people.get(contact, ""),
                            "kind": e.payload.get("kind", ""), "summary": e.payload.get("summary", ""),
                            "their_text": texts.get(orig, ""), "at": e.at.isoformat(),
                            "booked": any(x.type == "meeting_booked" for x in events),
                            "draft": {"id": d.id, "body": d.body, "approved": d.approved, "sent": bool(d.sent_at)}
                            if d else None})
        return JSONResponse(out)

    async def booked(request):
        from ..replies import mark_booked

        run = store.get_run(request.path_params["run_id"])
        name = mark_booked(run, store, (await request.json()).get("account", "")) if run else None
        return JSONResponse({"account": name}) if name else _error("No such account in this run.", 404)

    async def funnel_view(request):
        return JSONResponse({"columns": FUNNEL_COLUMNS, "rows": funnel_rows([r for _, r in lane_runs()], store)})

    async def excel(request):
        from ..sheet import write_accounts_xlsx

        path = write_accounts_xlsx([r for _, r in lane_runs()], store, out_dir / "gtm-system.xlsx")
        return FileResponse(path, filename="gtm-system.xlsx")

    async def start_job(request):
        data = await request.json()
        action = data.get("action")
        if action == "run":
            lane = data.get("lane")
            if lane not in LANES:
                return _error(f"Unknown lane {lane!r}.", 400)
            args = ["accounts", "--lane", lane, "--target", str(int(data.get("target") or 15))]
            seeds = PROJECT / "seeds" / f"{lane}.csv"
            if seeds.exists():
                args += ["--seeds", str(seeds)]
        elif action in ("resume", "followup") and data.get("run_id") in {r.id for r in store.runs()}:
            args = (["accounts", "--resume", data["run_id"]] if action == "resume"
                    else ["followup", "--run", data["run_id"]])  # safe mode only: never --live from here
        else:
            return _error("Unknown job.", 400)
        jid = uuid.uuid4().hex[:8]
        log = out_dir / "jobs" / f"{jid}.log"
        jobs[jid] = {"id": jid, "args": args, "log": log, "handle": launch(args, log),
                     "started": datetime.now(timezone.utc).isoformat(),
                     "run_id": data.get("run_id") if action == "resume" else None}
        return JSONResponse({"id": jid, "args": args})

    async def list_jobs(request):
        out = []
        for j in sorted(jobs.values(), key=lambda j: j["started"], reverse=True):
            h = j["handle"]
            code = h.poll() if hasattr(h, "poll") else None
            tail = ""
            if j["log"].exists():
                tail = "\n".join(j["log"].read_text(encoding="utf-8", errors="replace").splitlines()[-40:])
            out.append({"id": j["id"], "args": j["args"], "started": j["started"],
                        "state": "running" if code is None else ("finished" if code == 0 else f"stopped ({code})"),
                        "log": tail})
        return JSONResponse(out)

    routes = [
        Route("/", page),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/logout", logout, methods=["POST"]),
        Route("/api/me", me),
        Route("/api/searches", searches),
        Route("/api/searches", start_search, methods=["POST"]),
        Route("/api/search-options", search_options),
        Route("/api/searches/estimate", search_estimate, methods=["POST"]),
        Route("/api/searches/job/{jid}", search_job),
        Route("/api/searches/{run_id}", search_detail),
        Route("/api/lanes", lanes),
        Route("/api/runs/{run_id}/accounts", accounts),
        Route("/api/runs/{run_id}/review", review),
        Route("/api/runs/{run_id}/replies", replies),
        Route("/api/runs/{run_id}/booked", booked, methods=["POST"]),
        Route("/api/accounts/{bid}", account),
        Route("/api/accounts/{bid}/approve", approve_account, methods=["POST"]),
        Route("/api/messages/{mid}", edit_message, methods=["PUT"]),
        Route("/api/messages/{mid}/approve", approve_message, methods=["POST"]),
        Route("/api/funnel", funnel_view),
        Route("/api/excel", excel),
        Route("/api/jobs", start_job, methods=["POST"]),
        Route("/api/jobs", list_jobs, methods=["GET"]),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ]
    app = Starlette(routes=routes)
    app.add_middleware(BaseHTTPMiddleware, dispatch=_no_cache)
    app.add_middleware(BaseHTTPMiddleware, dispatch=_signed_in)
    # a new secret on every start: signing in again after a restart is expected
    app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32), same_site="strict", https_only=False)
    return app
