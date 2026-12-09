"""Google Workspace connector (Gmail + Google Calendar) via OAuth2."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]


class GoogleWorkspaceTool:
    def __init__(self, credentials_path: Path, token_path: Path) -> None:
        self.credentials_path = credentials_path
        self.token_path = token_path

    def status(self) -> dict[str, Any]:
        return {
            "credentials_present": self.credentials_path.exists(),
            "token_present": self.token_path.exists(),
            "ready": self.credentials_path.exists() and self.token_path.exists(),
        }

    def _get_credentials(self):
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            raise RuntimeError("Install google-api-python-client and google-auth-oauthlib.") from exc

        creds = None
        if self.token_path.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self.token_path.write_text(creds.to_json(), encoding="utf-8")
        if not creds or not creds.valid:
            if not self.credentials_path.exists():
                raise RuntimeError(
                    f"Google Workspace is not configured yet. Download OAuth Desktop credentials.json "
                    f"from Google Cloud Console to {self.credentials_path} and run `python -m app.tools.google_workspace`."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_path), SCOPES)
            creds = flow.run_local_server(port=0)
            self.token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds

    def _service(self, api: str, version: str):
        from googleapiclient.discovery import build

        return build(api, version, credentials=self._get_credentials())

    # --- Gmail ---
    def gmail_search(self, query: str = "is:unread", max_results: int = 8) -> dict[str, Any]:
        svc = self._service("gmail", "v1")
        resp = svc.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
        items = []
        for msg in resp.get("messages", []):
            meta = (
                svc.users()
                .messages()
                .get(userId="me", id=msg["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"])
                .execute()
            )
            headers = {h["name"]: h["value"] for h in meta.get("payload", {}).get("headers", [])}
            items.append(
                {
                    "id": msg["id"],
                    "from": headers.get("From", ""),
                    "subject": headers.get("Subject", "(no subject)"),
                    "date": headers.get("Date", ""),
                    "snippet": meta.get("snippet", ""),
                }
            )
        return {"query": query, "count": len(items), "messages": items}

    def gmail_read(self, message_id: str) -> dict[str, Any]:
        svc = self._service("gmail", "v1")
        msg = svc.users().messages().get(userId="me", id=message_id, format="full").execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        body = msg.get("snippet", "")
        parts = msg.get("payload", {}).get("parts", [])
        for part in parts:
            if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
                body = base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
                break
        return {
            "id": message_id,
            "from": headers.get("From", ""),
            "subject": headers.get("Subject", ""),
            "date": headers.get("Date", ""),
            "body": body[:6000],
        }

    def _encode_email(self, to: str, subject: str, body: str) -> str:
        email = EmailMessage()
        email["To"] = to
        email["Subject"] = subject
        email.set_content(body)
        return base64.urlsafe_b64encode(email.as_bytes()).decode("utf-8")

    def gmail_draft(self, to: str, subject: str, body: str) -> dict[str, Any]:
        svc = self._service("gmail", "v1")
        raw = self._encode_email(to, subject, body)
        draft = svc.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
        return {"status": "draft_created", "draft_id": draft["id"], "to": to, "subject": subject}

    def gmail_send(self, to: str, subject: str, body: str) -> dict[str, Any]:
        svc = self._service("gmail", "v1")
        raw = self._encode_email(to, subject, body)
        sent = svc.users().messages().send(userId="me", body={"raw": raw}).execute()
        return {"status": "sent", "message_id": sent["id"], "to": to, "subject": subject}

    # --- Google Calendar ---
    def gcal_list_events(self, max_results: int = 10) -> dict[str, Any]:
        svc = self._service("calendar", "v3")
        now = datetime.now(timezone.utc).isoformat()
        resp = (
            svc.events()
            .list(calendarId="primary", timeMin=now, maxResults=max_results, singleEvents=True, orderBy="startTime")
            .execute()
        )
        events = []
        for ev in resp.get("items", []):
            events.append(
                {
                    "id": ev.get("id"),
                    "summary": ev.get("summary", "(untitled)"),
                    "start": ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date"),
                    "end": ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date"),
                    "location": ev.get("location", ""),
                }
            )
        return {"count": len(events), "events": events}

    def gcal_create_event(
        self, summary: str, start_iso: str, end_iso: str, description: str = ""
    ) -> dict[str, Any]:
        svc = self._service("calendar", "v3")
        body = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_iso},
            "end": {"dateTime": end_iso},
        }
        created = svc.events().insert(calendarId="primary", body=body).execute()
        return {
            "status": "created",
            "id": created.get("id"),
            "summary": created.get("summary"),
            "link": created.get("htmlLink", ""),
        }


if __name__ == "__main__":
    from ..config import BACKEND_ROOT, settings

    tool = GoogleWorkspaceTool(
        BACKEND_ROOT / settings.google_credentials_path,
        BACKEND_ROOT / settings.google_token_path,
    )
    tool._get_credentials()
    print("Google Workspace OAuth token saved successfully!")
