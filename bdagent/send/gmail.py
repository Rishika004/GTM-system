"""Gmail API sender (OAuth desktop flow; token cached in token.json)."""
from __future__ import annotations

import base64
import re
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

QUOTE_START = re.compile(r"^(On .{0,200}wrote:|-{2,} ?Original Message|From: )", re.M)


def plain_reply(text: str) -> str:
    """The new part of a reply: everything before the quoted thread."""
    m = QUOTE_START.search(text)
    text = text[:m.start()] if m else text
    return "\n".join(line for line in text.splitlines() if not line.startswith(">")).strip()


def _body_text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"] + "==").decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        t = _body_text(part)
        if t:
            return t
    return ""


SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly"]


class GmailSender:
    def __init__(self, settings):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        token = Path(settings.gmail_token_file)
        creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
        if creds and creds.expired and creds.refresh_token:
            from google.auth.exceptions import RefreshError

            try:
                creds.refresh(Request())
            except RefreshError:  # expired or revoked: sign in again in the browser
                creds = None
        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(settings.gmail_credentials_file, SCOPES)
            creds = flow.run_local_server(port=0)
            token.write_text(creds.to_json(), encoding="utf-8")
        self.service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.sender_name = settings.sender_name

    def send(self, to: str, subject: str, body: str, thread_id: str | None = None) -> tuple[str, str]:
        msg = MIMEText(body, "plain", "utf-8")
        msg["To"], msg["Subject"] = to, subject
        payload = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
        if thread_id:
            payload["threadId"] = thread_id
        out = self.service.users().messages().send(userId="me", body=payload).execute()
        return out["id"], out["threadId"]

    def _thread(self, thread_id: str) -> list[dict]:
        t = self.service.users().threads().get(userId="me", id=thread_id, format="metadata",
                                               metadataHeaders=["From"]).execute()
        return t.get("messages", [])

    @staticmethod
    def _from(m: dict) -> str:
        return next((h["value"] for h in m.get("payload", {}).get("headers", []) if h["name"].lower() == "from"), "")

    def replies_since(self, thread_id: str, after: datetime) -> bool:
        cutoff = after.timestamp() * 1000
        return any("SENT" not in m.get("labelIds", []) and int(m.get("internalDate", 0)) > cutoff
                   and "mailer-daemon" not in self._from(m).lower() for m in self._thread(thread_id))

    def reply_text(self, thread_id: str, after: datetime) -> str | None:
        """Text of the first reply in the thread after `after`, or None if nobody has replied."""
        cutoff = after.timestamp() * 1000
        t = self.service.users().threads().get(userId="me", id=thread_id, format="full").execute()
        for m in t.get("messages", []):
            frm = self._from(m).lower()
            if "SENT" in m.get("labelIds", []) or int(m.get("internalDate", 0)) <= cutoff or "mailer-daemon" in frm:
                continue
            return plain_reply(_body_text(m.get("payload", {})))[:2000] or "(empty reply)"
        return None

    def meeting_with(self, address: str, after: datetime) -> bool:
        """A calendar invite or booking confirmation (Google Calendar, Cal.com, Calendly) naming `address`."""
        q = (f'"{address}" after:{int(after.timestamp())} (filename:ics OR subject:invitation '
             f'OR subject:"new event" OR subject:booked OR subject:confirmed)')
        out = self.service.users().messages().list(userId="me", q=q, maxResults=5).execute()
        return bool(out.get("messages"))

    def bounced(self, thread_id: str) -> bool:
        return any(x in self._from(m).lower() for m in self._thread(thread_id) for x in ("mailer-daemon", "postmaster"))
