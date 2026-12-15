"""Settings from environment variables (or a .env file next to the project)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


def _list(name: str) -> list[str]:
    return [x.strip().lower() for x in os.getenv(name, "").split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    owner_name: str = os.getenv("OWNER_NAME", "Alex")
    business_context: str = os.getenv(
        "BUSINESS_CONTEXT",
        "I run a small digital agency. Clients hire us for websites, AI automation and marketing.",
    )
    signature: str = os.getenv("SIGNATURE", "Best regards,\nAlex").replace("\\n", "\n")
    style_file: str = os.getenv("STYLE_FILE", str(ROOT / "style.md"))

    gmail_query: str = os.getenv("GMAIL_QUERY", "in:inbox is:unread newer_than:2d")
    max_emails: int = int(os.getenv("MAX_EMAILS", "25"))
    label_prefix: str = os.getenv("LABEL_PREFIX", "AI")
    create_drafts: bool = os.getenv("CREATE_DRAFTS", "true").lower() == "true"
    vip_senders: list[str] = field(default_factory=lambda: _list("VIP_SENDERS"))
    ignore_senders: list[str] = field(default_factory=lambda: _list("IGNORE_SENDERS"))

    credentials_file: str = os.getenv("GOOGLE_CREDENTIALS_FILE", str(ROOT / "credentials.json"))
    token_file: str = os.getenv("GOOGLE_TOKEN_FILE", str(ROOT / "token.json"))

    digest_dir: str = os.getenv("DIGEST_DIR", str(ROOT / "digests"))
    webhook_url: str = os.getenv("WEBHOOK_URL", "")

    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
    claude_effort: str = os.getenv("CLAUDE_EFFORT", "medium")

    @property
    def ai_enabled(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))

    def style_guide(self) -> str:
        path = Path(self.style_file)
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""


settings = Settings()
