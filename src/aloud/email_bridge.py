"""One-way, best-effort category alerts. Free-form agent content never goes to mail."""

from __future__ import annotations

import os
import re
import subprocess
import threading
from collections import deque
from email.message import EmailMessage
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aloud.config import Config
    from aloud.registry import Registry

# Do not interpolate incoming event text, raw tool names or session/project IDs.
SUMMARIES = {
    "question": "has a question.",
    "plan": "has a plan for review.",
    "permission": "needs permission.",
    "blocked": "is blocked.",
}

# Conservative single-mailbox subset; addresses cannot inject headers/argv options.
_MAILBOX = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z")


def _mailbox(value: object) -> bool:
    return isinstance(value, str) and len(value) <= 254 and bool(_MAILBOX.fullmatch(value))


class MailRelay:
    def __init__(self, config: Config, registry: Registry):
        self.config = config
        self.registry = registry
        self._lock = threading.Lock()
        self._pending: deque[tuple[str, str, str, str]] = deque()
        self._seen: deque[tuple[str, str]] = deque(maxlen=256)
        self._active = False

    @staticmethod
    def configured(config: Config) -> bool:
        return (
            _mailbox(config.attention_email_to)
            and _mailbox(config.attention_email_from)
            and isinstance(config.attention_email_mailer, str)
            and os.path.isabs(config.attention_email_mailer)
            and "\x00" not in config.attention_email_mailer
        )

    def offer(self, session_id: str) -> None:
        notice = self.registry.email_notice(session_id)
        if not notice:
            return
        arm, dedupe, kind, source = notice
        if kind not in SUMMARIES:
            return
        source = source if source in ("Claude", "Codex") else "Agent"
        key = (arm, dedupe)
        with self._lock:
            if key in self._seen or len(self._pending) >= 16:
                return
            self._seen.append(key)
            self._pending.append((session_id, arm, kind, source))
            if not self._active:
                self._active = True
                try:
                    threading.Thread(target=self._drain, daemon=True).start()
                except RuntimeError:
                    self._pending.clear()
                    self._active = False

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._pending:
                    self._active = False
                    return
                sid, arm, kind, source = self._pending.popleft()
            if self.registry.email_arm(sid) != arm:
                continue  # consent revoked or session re-armed while queued
            try:
                self._send(kind, source)
            except (OSError, ValueError, subprocess.SubprocessError):
                # No retries: a failing mailer may already have handed off the message.
                # Never log mailer output or message contents.
                continue

    def _send(self, kind: str, source: str) -> None:
        cfg = self.config
        msg = EmailMessage()
        msg["From"] = cfg.attention_email_from
        msg["To"] = cfg.attention_email_to
        msg["Subject"] = f"[Aloud attention] {kind}"
        msg.set_content(f"{source} {SUMMARIES[kind]} Open the original session on your Mac.")
        subprocess.run(
            [cfg.attention_email_mailer, "-oi", "-f", cfg.attention_email_from, "-t"],
            input=msg.as_bytes(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=True,
        )
