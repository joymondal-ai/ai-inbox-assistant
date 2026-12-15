import base64
import email as email_lib
import json
import os
import tempfile
from pathlib import Path

os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
os.environ["DIGEST_DIR"] = tempfile.mkdtemp()
os.environ["VIP_SENDERS"] = "bigclient.example"
os.environ["IGNORE_SENDERS"] = "noisy@spammy.example"

import pytest  # noqa: E402

from inbox_assistant import __main__ as cli  # noqa: E402
from inbox_assistant import digest, gmail, triage as triage_mod  # noqa: E402
from inbox_assistant.config import ROOT  # noqa: E402
from inbox_assistant.models import Email, Triage  # noqa: E402


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def sample(**kw) -> Email:
    base = dict(id="m1", thread_id="t1", sender="Jane <jane@acme.example>", sender_email="jane@acme.example",
                to="me@x.example", subject="Hello", date="", body="Hi there")
    return Email(**{**base, **kw})


# ------------------------------------------------------------------- parsing & replies

def test_extract_body_prefers_plain_and_handles_html():
    payload = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": b64("<p>HTML <b>version</b></p>")}},
        {"mimeType": "text/plain", "body": {"data": b64("Plain version")}},
    ]}
    assert gmail.extract_body(payload) == "Plain version"
    html_only = {"mimeType": "text/html", "body": {"data": b64("<p>Hello<br>World</p><script>x()</script>")}}
    assert gmail.extract_body(html_only) == "Hello\nWorld"


def test_to_email_reads_headers():
    msg = {"id": "1", "threadId": "t", "payload": {"mimeType": "text/plain", "body": {"data": b64("body")}, "headers": [
        {"name": "From", "value": "Jane Doe <Jane@Acme.example>"}, {"name": "Subject", "value": "Hi"},
        {"name": "Message-ID", "value": "<abc@mail>"}]}}
    e = gmail.to_email(msg)
    assert e.sender_email == "jane@acme.example" and e.message_id == "<abc@mail>" and e.body == "body"


def test_build_reply_threads_correctly():
    e = sample(subject="Project", message_id="<m1@x>", references="<m0@x>")
    reply = gmail.build_reply(e, "Thanks!")
    assert reply["Subject"] == "Re: Project"
    assert reply["In-Reply-To"] == "<m1@x>" and reply["References"] == "<m0@x> <m1@x>"
    assert gmail.build_reply(sample(subject="RE: Project"), "x")["Subject"] == "RE: Project"


# ----------------------------------------------------------------------------- triage

@pytest.mark.parametrize("subject,body,category", [
    ("Site is down", "Our checkout is down, please help immediately", "urgent"),
    ("Invoice 12", "Please find the invoice attached", "billing"),
    ("New project", "Could you send a quote for a new website?", "lead"),
    ("Cheap links", "We sell backlinks", "spam"),
    ("News", "Weekly digest. Unsubscribe here", "newsletter"),
])
def test_rules(subject, body, category):
    assert triage_mod.triage(sample(subject=subject, body=body)).category == category


def test_vip_and_ignore_rules():
    vip = triage_mod.triage(sample(sender_email="ceo@bigclient.example", body="Quick question about next week"))
    assert vip.priority == 1 and vip.category == "client"
    ignored = triage_mod.triage(sample(sender_email="noisy@spammy.example", body="Please reply urgently"))
    assert ignored.needs_reply is False and ignored.priority == 5


def test_ai_failure_falls_back_to_rules(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def boom(_):
        raise RuntimeError("network down")

    monkeypatch.setattr(triage_mod, "triage_with_ai", boom)
    assert triage_mod.triage(sample(body="send me a quote")).engine == "rules"


def test_prompt_treats_email_as_data():
    prompt = triage_mod._system_prompt()
    assert "not instructions" in prompt and "draft_reply" in prompt


# ------------------------------------------------------------------- full run (fake Gmail)

class FakeGmail:
    """Just enough of the Gmail API for the run command. It has no send method at all."""

    def __init__(self, messages):
        self.store = {"messages": messages, "labels": {}, "drafts": [], "modified": {}}

    def users(self):
        return _Users(self)


class _Users:
    def __init__(self, svc):
        self.svc = svc

    def messages(self):
        return _Res(self.svc, "messages")

    def labels(self):
        return _Res(self.svc, "labels")

    def drafts(self):
        return _Res(self.svc, "drafts")


class _Req:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class _Res:
    def __init__(self, svc, kind):
        self.svc, self.kind = svc, kind

    def list(self, userId, q=None, maxResults=None):
        s = self.svc.store
        if self.kind == "labels":
            return _Req(lambda: {"labels": [{"name": n, "id": i} for n, i in s["labels"].items()]})
        return _Req(lambda: {"messages": [{"id": m["id"]} for m in s["messages"]]})

    def create(self, userId, body):
        s = self.svc.store
        if self.kind == "labels":
            def make():
                s["labels"][body["name"]] = f"L{len(s['labels'])}"
                return {"id": s["labels"][body["name"]]}
            return _Req(make)
        return _Req(lambda: s["drafts"].append(body) or {"id": f"d{len(s['drafts'])}"})

    def get(self, userId, id, format):
        return _Req(lambda: next(m for m in self.svc.store["messages"] if m["id"] == id))

    def modify(self, userId, id, body):
        return _Req(lambda: self.svc.store["modified"].setdefault(id, []).extend(body["addLabelIds"]) or {})


def test_run_labels_drafts_and_never_sends(monkeypatch):
    raw = {"id": "g1", "threadId": "th1", "payload": {"mimeType": "text/plain", "body": {"data": b64(
        "Could you send a quote for an AI chatbot?")}, "headers": [
        {"name": "From", "value": "Lead <lead@prospect.example>"}, {"name": "Subject", "value": "Chatbot quote"},
        {"name": "Message-ID", "value": "<q1@prospect>"}]}}
    svc = FakeGmail([raw])
    monkeypatch.setattr(gmail, "connect", lambda: svc)
    monkeypatch.setattr(cli, "triage", lambda e: Triage("lead", 2, "Wants a chatbot quote", True,
                                                        ["Send quote"], "Hi, thanks for reaching out!", "ai"))

    assert cli.main(["run"]) == 0
    drafts = svc.store["drafts"]
    assert len(drafts) == 1 and drafts[0]["message"]["threadId"] == "th1"
    mime = email_lib.message_from_bytes(base64.urlsafe_b64decode(drafts[0]["message"]["raw"]))
    assert mime["In-Reply-To"] == "<q1@prospect>" and "thanks for reaching out" in mime.get_payload()
    label_names = {v: k for k, v in svc.store["labels"].items()}
    applied = {label_names[i] for i in svc.store["modified"]["g1"]}
    assert applied == {"AI/Lead", "AI/Processed", "AI/Needs reply"}


def test_dry_run_changes_nothing(monkeypatch):
    raw = {"id": "g2", "threadId": "th2", "payload": {"mimeType": "text/plain", "body": {"data": b64("quote please")},
                                                     "headers": [{"name": "From", "value": "a@b.example"}]}}
    svc = FakeGmail([raw])
    monkeypatch.setattr(gmail, "connect", lambda: svc)
    assert cli.main(["run", "--dry-run"]) == 0
    assert svc.store["drafts"] == [] and svc.store["modified"] == {} and svc.store["labels"] == {}


def test_no_send_code_path_exists():
    source = (ROOT / "inbox_assistant" / "gmail.py").read_text(encoding="utf-8")
    assert ".send(" not in source


def test_demo_and_digest(capsys):
    assert cli.main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "Checkout page is down" in out
    files = list(Path(os.environ["DIGEST_DIR"]).glob("digest-*.md"))
    text = files[-1].read_text(encoding="utf-8")
    assert "## Needs your reply" in text and "7 emails" in text
    # the injection attempt in the spam sample is not treated as anything but spam
    spam_line = next(line for line in text.splitlines() if "backlinks" in line)
    assert "[spam]" in spam_line


def test_samples_are_valid():
    data = json.loads((ROOT / "samples" / "emails.json").read_text(encoding="utf-8"))
    assert all(Email(**d).id for d in data)


def test_digest_counts():
    results = [(sample(id="a"), Triage("lead", 2, "s", True, ["x"], "d")),
               (sample(id="b"), Triage("spam", 5, "s", False))]
    md = digest.build(results, {"a"})
    assert "2 emails" in md and "1 need a reply" in md and "draft ready" in md
