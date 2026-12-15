"""Daily digest: what came in, what matters, what was drafted."""

import json
import logging
import urllib.request
from datetime import datetime
from pathlib import Path

from .config import settings
from .models import Email, Triage

log = logging.getLogger(__name__)
ICON = {"urgent": "!!", "client": "*", "lead": "$", "billing": "#", "support": "?"}


def build(results: list[tuple[Email, Triage]], drafted: set[str]) -> str:
    ordered = sorted(results, key=lambda pair: (pair[1].priority, pair[1].category))
    needs = [p for p in ordered if p[1].needs_reply]
    fyi = [p for p in ordered if not p[1].needs_reply and p[1].category not in {"spam", "newsletter", "notification"}]
    noise = [p for p in ordered if p[1].category in {"spam", "newsletter", "notification"}]

    lines = [
        f"# Inbox digest - {datetime.now().strftime('%A %d %B %Y, %H:%M')}",
        "",
        f"**{len(results)} emails** | **{len(needs)} need a reply** | "
        f"**{len(drafted)} drafts ready** in Gmail | {len(noise)} low-value (newsletters, notifications, spam)",
        "",
    ]
    if needs:
        lines += ["## Needs your reply", ""]
        for email, t in needs:
            mark = " - draft ready" if email.id in drafted else ""
            lines.append(f"- **P{t.priority} [{t.category}] {email.subject}** - {email.sender}{mark}")
            lines.append(f"  - {t.summary}")
            lines += [f"  - [ ] {item}" for item in t.action_items]
        lines.append("")
    if fyi:
        lines += ["## For your information", ""]
        lines += [f"- [{t.category}] {e.subject} - {t.summary}" for e, t in fyi]
        lines.append("")
    if noise:
        lines += ["## Low value", ""]
        lines += [f"- [{t.category}] {e.subject} ({e.sender_email})" for e, t in noise]
    return "\n".join(lines).rstrip() + "\n"


def save(markdown: str) -> Path:
    folder = Path(settings.digest_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"digest-{datetime.now().strftime('%Y-%m-%d-%H%M')}.md"
    path.write_text(markdown, encoding="utf-8")
    return path


def post(markdown: str) -> None:
    """Send the digest to Slack / Teams / Discord / Zapier through one incoming webhook."""
    if not settings.webhook_url:
        return
    body = json.dumps({"text": markdown[:3900]}).encode()
    request = urllib.request.Request(settings.webhook_url, data=body, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=10).close()
    except Exception:
        log.exception("Posting digest failed")
