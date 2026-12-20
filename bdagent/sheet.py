"""Stage 6: the deliverable. Google Sheet (5 tabs) plus CSV copies, from what is in the store."""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

TOP50_COLUMNS = ["Rank", "Company name + website", "Type of business", "City and number of sites",
                 "Approx. number of hands-on workers", "Hands-on work we could record", "Why this company",
                 "Person to contact", "Backup contact", "Source", "First channel", "Opening email / DM", "Priority",
                 "Checked by you", "Edited by hand"]
EVIDENCE_COLUMNS = ["Business", "Field", "Value", "Source URL", "Quote", "Verified"]
REVIEW_COLUMNS = ["Business", "Website or Maps", "City", "Reason", "Score"]
REJECTED_COLUMNS = ["Business", "Website or Maps", "City", "Reason"]
OUTREACH_COLUMNS = ["Business", "Channel", "Step", "Approved", "Real recipient", "Actually sent to", "Sent at",
                    "Subject", "Message"]
CHANNEL_LABEL = {"email": "Email", "linkedin_invite": "LinkedIn", "linkedin_dm": "LinkedIn",
                 "whatsapp_voice": "WhatsApp voice note", "whatsapp_text": "WhatsApp", "callflow_call": "AI call"}


def _person(c) -> str:
    if not c:
        return ""
    s = c.name + (f" — {c.title}" if c.title else "")
    return s + (" (1 source)" if c.confidence == "single_source" else "")


def _link(b) -> str:
    return b.website or b.maps_url or ""


def top50_rows(run, store) -> list[list[str]]:
    ranked = sorted((b for b in store.businesses(run.id) if b.rank), key=lambda b: b.rank)
    msgs: dict[str, list] = {}
    for m in store.messages(run.id):
        if not m.cancelled:
            msgs.setdefault(m.business_id, []).append(m)
    rows = []
    for b in ranked:
        cs = {c.role: c for c in store.contacts(b.id)}
        sources = [u for u in [b.maps_url, b.website] if u]
        for c in cs.values():
            sources += c.sources
        prefer = "linkedin_invite" if (b.first_channel or "").startswith("LinkedIn") else "email"
        first = sorted((m for m in msgs.get(b.id, []) if m.step == 0), key=lambda m: m.channel != prefer)
        opening = ""
        if first:
            m = first[0]
            opening = (f"Subject: {m.subject}\n\n" if m.subject else "") + m.body
        workers = f"{b.worker_estimate} ({b.worker_method})" if b.worker_estimate else ""
        rows.append([
            str(b.rank), f"{b.name} — {_link(b)}", b.sub_type or "",
            f"{b.city} · {b.num_sites} site{'s' if b.num_sites != 1 else ''}", workers, "; ".join(b.tasks[:3]),
            b.why or "", _person(cs.get("primary")), _person(cs.get("backup")),
            "\n".join(dict.fromkeys(sources)),
            b.first_channel or (CHANNEL_LABEL.get(first[0].channel, "") if first else ""), opening,
            b.priority or "", "No", "No"])
    return rows


def evidence_rows(run, store) -> list[list[str]]:
    rows = []
    for b in store.businesses(run.id):
        for e in store.evidence(b.id):
            rows.append([b.name, e.field, e.value, e.source_url, e.quote, "Yes" if e.verified else "No"])
    return rows


def review_rows(run, store) -> list[list[str]]:
    return [[b.name, _link(b), b.city, b.reject_reason or "", f"{b.score:.3f}"]
            for b in store.businesses(run.id, status="needs_review")]


def rejected_rows(run, store) -> list[list[str]]:
    return [[b.name, _link(b), b.city, b.reject_reason or ""] for b in store.businesses(run.id, status="rejected")]


def outreach_rows(run, store) -> list[list[str]]:
    names = {b.id: b.name for b in store.businesses(run.id)}
    return [[names.get(m.business_id, m.business_id), m.channel, str(m.step), "Yes" if m.approved else "No",
             m.real_recipient or "", m.actual_recipient or "", m.sent_at.isoformat() if m.sent_at else "",
             m.subject or "", m.body] for m in store.messages(run.id)]


def _tabs(run, store) -> list[tuple[str, list[str], list[list[str]]]]:
    return [("Top 50", TOP50_COLUMNS, top50_rows(run, store)),
            ("Evidence", EVIDENCE_COLUMNS, evidence_rows(run, store)),
            ("Needs review", REVIEW_COLUMNS, review_rows(run, store)),
            ("Rejected", REJECTED_COLUMNS, rejected_rows(run, store)),
            ("Outreach log", OUTREACH_COLUMNS, outreach_rows(run, store))]


def write_csv(run, store, out_dir: Path) -> Path:
    folder = Path(out_dir) / run.id
    folder.mkdir(parents=True, exist_ok=True)
    for name, header, rows in _tabs(run, store):
        with open(folder / (name.lower().replace(" ", "_") + ".csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
    return folder / "top_50.csv"


def _client(settings):
    import gspread

    return gspread.service_account(filename=settings.google_service_account_file or "service_account.json")


def publish_sheet(run, store, settings, *, gc=None) -> str:
    gc = gc or _client(settings)
    sheet_id = run.counters.get("sheet_id") or settings.google_sheet_id
    if sheet_id:
        sh = gc.open_by_key(sheet_id)
    else:
        sh = gc.create(f"BD Agent — {run.industry} — {run.city} — {date.today().isoformat()}")
    existing = {ws.title: ws for ws in sh.worksheets()}
    for i, (name, header, rows) in enumerate(_tabs(run, store)):
        values = [header] + rows
        if name in existing:
            ws = existing[name]
            ws.clear()
        elif i == 0:
            ws = sh.sheet1
            ws.update_title(name)
        else:
            ws = sh.add_worksheet(title=name, rows=max(len(values) + 5, 20), cols=len(header))
        ws.update(range_name="A1", values=values)
        ws.freeze(rows=1)
        ws.format("1:1", {"textFormat": {"bold": True}})
    if settings.sheet_share_email and not run.counters.get("sheet_id"):
        sh.share(settings.sheet_share_email, perm_type="user", role="writer", notify=False)
    store.set_counter(run.id, "sheet_id", sh.id)
    store.set_counter(run.id, "sheet_url", sh.url)
    return sh.url


def read_checks(sheet_url: str, settings, *, gc=None) -> list[tuple[int, str, str]]:
    gc = gc or _client(settings)
    values = gc.open_by_url(sheet_url).worksheet("Top 50").get_all_values()
    out = []
    for row in values[1:]:
        if row and row[0].strip().isdigit():
            row = row + [""] * (15 - len(row))
            out.append((int(row[0]), row[13].strip(), row[14].strip()))
    return out


# ---- account mode -------------------------------------------------------------------------------------------

ACCOUNT_COLUMNS = ["Rank", "Account + website", "Type", "Region", "Why now (signals)", "Score breakdown",
                   "Person 1 (role)", "Person 2 (role)", "Person 3 (role)", "First email", "Brief file", "Priority",
                   "Checked by you", "Edited by hand"]
LANE_TABS = {"buyers": "Buyers", "investors": "Investors", "partners": "Partners"}
ACCOUNT_EVIDENCE_COLUMNS = ["Lane", "Account", "Field", "Value", "Date", "Source URL", "Quote", "Verified"]
ACCOUNT_REVIEW_COLUMNS = ["Lane", "Account", "Website", "Reason", "Score"]
ACCOUNT_REJECTED_COLUMNS = ["Lane", "Account", "Website", "Reason"]
DRAFT_COLUMNS = ["Lane", "Account", "Person", "Channel", "Subject", "Body", "Approved", "Step", "Message id"]


def _lane(run) -> str:
    from .lanes import lane_of

    return lane_of(run.industry) or run.industry


def _account_person(c) -> str:
    if not c:
        return ""
    s = f"{c.name}" + (f" — {c.title}" if c.title else "") + f" ({c.role_key or c.role})"
    if c.confidence == "single_source":
        s += " (1 source)"
    if not c.title_current:
        s += " (check title)"
    return s + (f" · {c.email}" if c.email else f" · {c.linkedin_url}" if c.linkedin_url else "")


def account_rows(run, store) -> list[list[str]]:
    from .accounts.brief import slug

    rows = []
    ranked = sorted((b for b in store.businesses(run.id) if b.rank is not None), key=lambda b: b.rank)
    msgs = store.messages(run.id, channel="email")
    for b in ranked:
        cs = sorted(store.contacts(b.id), key=lambda c: c.role != "primary")
        people = [_account_person(c) for c in cs[:3]] + [""] * (3 - len(cs[:3]))
        primary = cs[0] if cs else None
        first = next((m for m in msgs if m.business_id == b.id and primary and m.contact_id == primary.id), None) \
            or next((m for m in msgs if m.business_id == b.id), None)
        rows.append([str(b.rank), f"{b.name} — {b.website or ''}", b.sub_type or "", b.city,
                     "\n".join(b.signals) or "seed account (no checked signal)",
                     " · ".join(f"{k} {v:g}" for k, v in b.score_breakdown.items()) + f" = {b.score:.3f}",
                     *people, (f"{first.subject}\n\n{first.body}" if first else ""),
                     f"briefs/{b.rank:02d}-{slug(b.name)}.md", b.priority or "", "", ""])
    return rows


def _account_tabs(runs, store) -> list[tuple[str, list[str], list[list[str]]]]:
    from .funnel import FUNNEL_COLUMNS, funnel_rows

    tabs = [(LANE_TABS.get(_lane(r), _lane(r).title()), ACCOUNT_COLUMNS, account_rows(r, store)) for r in runs]
    tabs.append(("Funnel", FUNNEL_COLUMNS, funnel_rows(runs, store)))
    ev, rev, rej, drafts = [], [], [], []
    for r in runs:
        lane = _lane(r)
        names = {}
        for b in store.businesses(r.id):
            names[b.id] = b.name
            for e in store.evidence(b.id):
                ev.append([lane, b.name, e.field, e.value, e.date or "", e.source_url, e.quote,
                           "Yes" if e.verified else "No"])
            if b.status == "needs_review":
                rev.append([lane, b.name, b.website or "", b.reject_reason or "", f"{b.score:.3f}"])
            elif b.status == "rejected":
                rej.append([lane, b.name, b.website or "", b.reject_reason or ""])
            people = {c.id: c.name for c in store.contacts(b.id)}
            for m in (m for m in store.messages(r.id) if m.business_id == b.id):
                drafts.append([lane, b.name, people.get(m.contact_id, ""), m.channel, m.subject or "", m.body,
                               "Yes" if m.approved else "No", f"day {m.step}" if m.kind == "sequence" else "reply",
                               m.id])
    return tabs + [("Evidence", ACCOUNT_EVIDENCE_COLUMNS, ev), ("Needs review", ACCOUNT_REVIEW_COLUMNS, rev),
                   ("Rejected", ACCOUNT_REJECTED_COLUMNS, rej), ("Drafts", DRAFT_COLUMNS, drafts)]


def write_accounts_csv(run, store, out_dir: Path) -> Path:
    folder = Path(out_dir) / run.id
    folder.mkdir(parents=True, exist_ok=True)
    names = {0: "accounts"}
    for i, (name, header, rows) in enumerate(_account_tabs([run], store)):
        fname = names.get(i, name.lower().replace(" ", "_"))
        with open(folder / f"{fname}.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
    return folder / "accounts.csv"


XLSX_WIDTHS = {"Account + website": 34, "Why now (signals)": 60, "Score breakdown": 40, "First email": 70,
               "Person 1 (role)": 38, "Person 2 (role)": 38, "Person 3 (role)": 38, "Body": 80, "Quote": 70,
               "Value": 40, "Source URL": 40, "Reason": 50}


def write_accounts_xlsx(runs, store, path: Path) -> Path:
    """One Excel file for every lane, the same tabs as the Google Sheet (for when there is no service account)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)
    for name, header, rows in _account_tabs(runs, store):
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in rows:
            ws.append(r)
        for i, h in enumerate(header, start=1):
            c = ws.cell(row=1, column=i)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A5F")
            ws.column_dimensions[c.column_letter].width = XLSX_WIDTHS.get(h, 16)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def publish_accounts_sheet(runs, store, settings, *, gc=None) -> str:
    """One Google Sheet for the demo: a tab per lane, then Evidence, Needs review, Rejected and Drafts."""
    gc = gc or _client(settings)
    sh = gc.open_by_key(settings.google_sheet_id) if settings.google_sheet_id else \
        gc.create(f"GTM System — accounts — {date.today().isoformat()}")
    existing = {ws.title: ws for ws in sh.worksheets()}
    for i, (name, header, rows) in enumerate(_account_tabs(runs, store)):
        values = [header] + rows
        if name in existing:
            ws = existing[name]
            ws.clear()
        elif i == 0:
            ws = sh.sheet1
            ws.update_title(name)
        else:
            ws = sh.add_worksheet(title=name, rows=max(len(values) + 5, 20), cols=len(header))
        ws.update(range_name="A1", values=values)
        ws.freeze(rows=1)
        ws.format("1:1", {"textFormat": {"bold": True}})
    if settings.sheet_share_email and not settings.google_sheet_id:
        sh.share(settings.sheet_share_email, perm_type="user", role="writer", notify=False)
    for r in runs:
        store.set_counter(r.id, "sheet_url", sh.url)
    return sh.url
