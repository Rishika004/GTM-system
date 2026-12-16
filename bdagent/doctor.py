"""`bdagent doctor`: what works with the keys you have, and exactly how to fix what does not."""
from __future__ import annotations

from pathlib import Path

Row = tuple[str, str, bool, str]


def doctor(settings) -> list[Row]:
    s = settings
    sa = s.google_service_account_file or "service_account.json"
    rows: list[Row] = [
        ("Tier 0", "LLM", bool(s.anthropic_api_key or s.gemini_api_key),
         "Set ANTHROPIC_API_KEY (https://console.anthropic.com) or GEMINI_API_KEY (https://aistudio.google.com/apikey)"),
        ("Tier 0", "Google Sheet (else CSV only)", Path(sa).exists(),
         f"Put a service-account JSON at {sa} (GOOGLE_SERVICE_ACCOUNT_FILE) and enable Sheets + Drive APIs: "
         "https://console.cloud.google.com/apis/library/sheets.googleapis.com"),
        ("Tier 0", "Serper (account search, news, LinkedIn people)", bool(s.serper_api_key),
         "Set SERPER_API_KEY: https://serper.dev (2,500 free searches)"),
        ("Tier 0", "TheirStack (GPU hiring signals from job posts)", bool(s.theirstack_api_key),
         "Optional; without it job boards are searched through Serper. Set THEIRSTACK_API_KEY: "
         "https://app.theirstack.com/settings/api-key (free plan: about 200 credits a month)"),
        ("Tier 0", "Hunter (personal emails seen on web pages)", bool(s.hunter_api_key),
         "Optional. Set HUNTER_API_KEY: https://hunter.io/api-keys (free: 50 emails a month)"),
        ("Tier 1", "Gmail sending", Path(s.gmail_credentials_file).exists(),
         f"Download an OAuth client (Desktop app) as {s.gmail_credentials_file}: "
         "https://developers.google.com/gmail/api/quickstart/python"),
        ("Tier 1", "TEST_EMAIL (safe-mode recipient)", bool(s.test_email), "Set TEST_EMAIL to your own address"),
        ("Tier 2", "LinkedIn via Unipile", bool(s.unipile_api_key and s.unipile_dsn and s.unipile_account_id),
         "Set UNIPILE_API_KEY, UNIPILE_DSN, UNIPILE_ACCOUNT_ID: https://www.unipile.com"),
        ("Tier 2", "TEST_LINKEDIN_URL (safe-mode recipient)", bool(s.test_linkedin_url),
         "Set TEST_LINKEDIN_URL to your own (or a friend's) LinkedIn profile URL"),
    ]
    return rows
