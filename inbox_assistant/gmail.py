"""Thin Gmail API layer: read messages, add labels, create reply drafts.

Scope used: gmail.modify (read + label + drafts). The assistant has no code path that
sends email: replies are only ever saved as drafts for a human to review.
"""

import base64
import re
from email.message import EmailMessage
from email.utils import parseaddr
from html import unescape
from pathlib import Path

from .config import settings
from .models import Email

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
PROCESSED = "Processed"


def connect():
    """Return an authorised Gmail service, running the browser sign-in the first time."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    token = Path(settings.token_file)
    if token.exists():
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not Path(settings.credentials_file).exists():
                raise SystemExit(
                    f"Missing {settings.credentials_file}. See README > Connect Gmail to create it."
                )
            flow = InstalledAppFlow.from_client_secrets_file(settings.credentials_file, SCOPES)
            creds = flow.run_local_server(port=0)
        token.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


# ----------------------------------------------------------------------------- parsing

def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", html)
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def extract_body(payload: dict) -> str:
    """Prefer text/plain; fall back to text/html converted to text."""
    plain, html = [], []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            html.append(_decode(data))
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    if plain:
        return "\n".join(plain).strip()
    return _html_to_text("\n".join(html))


def to_email(message: dict) -> Email:
    headers = {h["name"].lower(): h["value"] for h in message.get("payload", {}).get("headers", [])}
    sender = headers.get("from", "")
    return Email(
        id=message["id"],
        thread_id=message.get("threadId", ""),
        sender=sender,
        sender_email=parseaddr(sender)[1].lower(),
        to=headers.get("to", ""),
        subject=headers.get("subject", "(no subject)"),
        date=headers.get("date", ""),
        body=extract_body(message.get("payload", {})),
        message_id=headers.get("message-id", ""),
        references=headers.get("references", ""),
    )


# ----------------------------------------------------------------------------- actions

def fetch(service, query: str, limit: int) -> list[Email]:
    query = f'{query} -label:"{settings.label_prefix}/{PROCESSED}"'
    listing = service.users().messages().list(userId="me", q=query, maxResults=limit).execute()
    emails = []
    for ref in listing.get("messages", []):
        msg = service.users().messages().get(userId="me", id=ref["id"], format="full").execute()
        emails.append(to_email(msg))
    return emails


def ensure_labels(service, names: list[str]) -> dict[str, str]:
    existing = {
        lbl["name"]: lbl["id"] for lbl in service.users().labels().list(userId="me").execute().get("labels", [])
    }
    for name in names:
        if name not in existing:
            created = service.users().labels().create(
                userId="me",
                body={"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"},
            ).execute()
            existing[name] = created["id"]
    return existing


def add_labels(service, message_id: str, label_ids: list[str]) -> None:
    service.users().messages().modify(userId="me", id=message_id, body={"addLabelIds": label_ids}).execute()


def build_reply(email: Email, body: str, from_addr: str = "") -> EmailMessage:
    reply = EmailMessage()
    reply["To"] = email.sender
    if from_addr:
        reply["From"] = from_addr
    subject = email.subject or ""
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if email.message_id:
        reply["In-Reply-To"] = email.message_id
        reply["References"] = f"{email.references} {email.message_id}".strip()
    reply.set_content(body)
    return reply


def create_draft(service, email: Email, body: str) -> str:
    raw = base64.urlsafe_b64encode(build_reply(email, body).as_bytes()).decode()
    draft = service.users().drafts().create(
        userId="me", body={"message": {"raw": raw, "threadId": email.thread_id}}
    ).execute()
    return draft["id"]
