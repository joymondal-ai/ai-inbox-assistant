"""Command line:

    python -m inbox_assistant demo            # try it on sample emails, no Gmail needed
    python -m inbox_assistant login           # one-time Google sign-in
    python -m inbox_assistant run             # triage Gmail, label, draft replies, write digest
    python -m inbox_assistant run --dry-run   # same, but change nothing in Gmail
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from . import digest, gmail
from .config import ROOT, settings
from .models import Email
from .triage import triage

log = logging.getLogger("inbox_assistant")


def _print_result(email: Email, t) -> None:
    print(f"\n[P{t.priority}] {t.category.upper():<12} {email.subject}")
    print(f"    from: {email.sender}")
    print(f"    {t.summary}")
    for item in t.action_items:
        print(f"    - {item}")
    if t.draft_reply:
        print("    --- draft reply ---")
        print("    " + t.draft_reply.replace("\n", "\n    "))


def cmd_demo(_args) -> int:
    samples = json.loads((ROOT / "samples" / "emails.json").read_text(encoding="utf-8"))
    emails = [Email(**s) for s in samples]
    mode = "AI (Claude)" if settings.ai_enabled else "rules only - set ANTHROPIC_API_KEY for AI triage and drafts"
    print(f"Demo on {len(emails)} sample emails. Engine: {mode}")
    results = [(e, triage(e)) for e in emails]
    for email, t in sorted(results, key=lambda p: p[1].priority):
        _print_result(email, t)
    drafted = {e.id for e, t in results if t.draft_reply}
    path = digest.save(digest.build(results, drafted))
    print(f"\nDigest written to {path}")
    return 0


def cmd_login(_args) -> int:
    gmail.connect()
    print("Signed in. Token saved; you won't need to sign in again on this machine.")
    return 0


def cmd_run(args) -> int:
    service = gmail.connect()
    emails = gmail.fetch(service, settings.gmail_query, settings.max_emails)
    print(f"{len(emails)} new emails matching: {settings.gmail_query}")
    if not emails:
        return 0

    prefix = settings.label_prefix
    labels = {}
    if not args.dry_run:
        names = [f"{prefix}/{gmail.PROCESSED}", f"{prefix}/Needs reply"] + [
            f"{prefix}/{c.capitalize()}" for c in
            ("urgent", "client", "lead", "billing", "support", "personal", "newsletter", "notification", "spam", "other")
        ]
        labels = gmail.ensure_labels(service, names)

    results, drafted = [], set()
    for email in emails:
        t = triage(email)
        results.append((email, t))
        _print_result(email, t)
        if args.dry_run:
            continue
        to_add = [labels[f"{prefix}/{t.category.capitalize()}"], labels[f"{prefix}/{gmail.PROCESSED}"]]
        if t.needs_reply:
            to_add.append(labels[f"{prefix}/Needs reply"])
        if t.draft_reply and settings.create_drafts:
            gmail.create_draft(service, email, t.draft_reply)
            drafted.add(email.id)
        gmail.add_labels(service, email.id, to_add)

    markdown = digest.build(results, drafted)
    path = digest.save(markdown)
    if not args.dry_run:
        digest.post(markdown)
    print(f"\nDone. {len(drafted)} drafts created. Digest: {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="inbox_assistant", description="AI triage and reply drafts for Gmail.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="run on sample emails (no Gmail needed)").set_defaults(func=cmd_demo)
    sub.add_parser("login", help="sign in to Gmail once").set_defaults(func=cmd_login)
    run = sub.add_parser("run", help="process new Gmail messages")
    run.add_argument("--dry-run", action="store_true", help="don't label or draft, just report")
    run.set_defaults(func=cmd_run)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
