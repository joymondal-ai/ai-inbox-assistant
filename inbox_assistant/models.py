"""Plain data classes for an email and its triage result."""

from dataclasses import dataclass, field

CATEGORIES = ["urgent", "client", "lead", "billing", "support", "personal", "newsletter", "notification", "spam", "other"]


@dataclass
class Email:
    id: str
    thread_id: str
    sender: str          # "Jane Doe <jane@acme.com>"
    sender_email: str    # "jane@acme.com"
    to: str
    subject: str
    date: str
    body: str
    message_id: str = ""     # RFC 822 Message-ID header, used for threading replies
    references: str = ""


@dataclass
class Triage:
    category: str
    priority: int                     # 1 = drop everything, 5 = whenever
    summary: str
    needs_reply: bool
    action_items: list[str] = field(default_factory=list)
    draft_reply: str = ""
    engine: str = "rules"
