"""Hand approved sequences to Instantly: an import CSV (always), or an upload through Instantly's API v2.

Each person becomes one lead; the three emails of their sequence travel as custom variables, so the Instantly
campaign is three steps that each print a variable ({{subject_1}}, {{body_1}}, {{body_2}}, {{body_3}}).
Only approved sequences, and only people with an email printed on their own company's site, are exported.
The upload is safe by default: it sends ONE lead whose email is your TEST_EMAIL, to check the templates.
"""
from __future__ import annotations

import csv
from pathlib import Path

from ..lanes import lane_of

API = "https://api.instantly.ai/api/v2/leads"
UPLOAD_CONFIRMATION = "UPLOAD REAL LEADS TO INSTANTLY"
INSTANTLY_COLUMNS = ["email", "first_name", "last_name", "company_name", "website", "personalization",
                     "job_title", "linkedin_url", "lane", "rank", "subject_1", "body_1", "body_2", "body_3"]
CUSTOM = ["job_title", "linkedin_url", "lane", "rank", "subject_1", "body_1", "body_2", "body_3"]

SEQUENCE_GUIDE = """Instantly campaign for these leads (import instantly-leads.csv into the campaign first)

Step 1 - day 0
  Subject: {{subject_1}}
  Body:    {{body_1}}
Step 2 - wait 3 days (leave the subject empty so it replies in the same thread)
  Body:    {{body_2}}
Step 3 - wait 7 days (day 10)
  Body:    {{body_3}}

The day-6 LinkedIn message is not an email: it stays in bdagent (bdagent followup) or goes to your LinkedIn tool.
Every body already ends with the opt-out line. Turn off Instantly's own tracking links if you want plain text.
"""


class InstantlyRefused(Exception):
    pass


def instantly_rows(run, store) -> list[dict[str, str]]:
    lane = lane_of(run.industry) or run.industry
    rows = []
    for b in sorted((b for b in store.businesses(run.id) if b.rank is not None), key=lambda b: b.rank):
        msgs = [m for m in store.business_messages(b.id) if m.kind == "sequence" and m.channel == "email"]
        for c in store.contacts(b.id):
            if not c.email or c.email_status not in ("found", "generic"):
                continue
            mine = {m.step: m for m in msgs if m.contact_id == c.id and m.approved}
            if 0 not in mine:
                continue
            first, _, last = c.name.partition(" ")
            rows.append({"email": c.email, "first_name": first, "last_name": last, "company_name": b.name,
                         "website": b.website or "", "personalization": (b.signals[0] if b.signals else ""),
                         "job_title": c.title or "", "linkedin_url": c.linkedin_url or "", "lane": lane,
                         "rank": str(b.rank), "subject_1": mine[0].subject or "", "body_1": mine[0].body,
                         "body_2": mine[3].body if 3 in mine else "", "body_3": mine[10].body if 10 in mine else ""})
    return rows


def write_instantly(run, store, out_dir: Path) -> Path:
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "instantly-leads.csv"
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=INSTANTLY_COLUMNS)
        w.writeheader()
        w.writerows(instantly_rows(run, store))
    (folder / "instantly-sequence.txt").write_text(SEQUENCE_GUIDE, encoding="utf-8")
    return path


def push_leads(rows: list[dict[str, str]], settings, client, *, live: bool, confirmation: str | None = None) -> int:
    """Add leads to the campaign in INSTANTLY_CAMPAIGN_ID. Safe mode uploads one lead addressed to TEST_EMAIL."""
    if not (settings.instantly_api_key and settings.instantly_campaign_id):
        raise InstantlyRefused("Set INSTANTLY_API_KEY and INSTANTLY_CAMPAIGN_ID in .env first.")
    if live and confirmation != UPLOAD_CONFIRMATION:
        raise InstantlyRefused(f'Upload refused: type exactly "{UPLOAD_CONFIRMATION}" to upload real leads.')
    if not live:
        if not settings.test_email:
            raise InstantlyRefused("Safe mode needs TEST_EMAIL in .env.")
        rows = [{**rows[0], "email": settings.test_email}] if rows else []
    headers = {"Authorization": f"Bearer {settings.instantly_api_key}"}
    for r in rows:
        body = {"campaign": settings.instantly_campaign_id, "email": r["email"], "first_name": r["first_name"],
                "last_name": r["last_name"], "company_name": r["company_name"], "website": r["website"],
                "personalization": r["personalization"], "custom_variables": {k: r[k] for k in CUSTOM}}
        resp = client.post(API, json=body, headers=headers, timeout=30)
        if resp.status_code >= 400:
            raise InstantlyRefused(f"Instantly answered {resp.status_code}: {resp.text[:200]}")
    return len(rows)
