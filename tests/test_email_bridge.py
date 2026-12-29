from __future__ import annotations

import json
import subprocess
import threading
import time
from dataclasses import asdict, replace
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import Mock

import pytest

from aloud.attention import normalize_attention_event
from aloud.config import Config
from aloud.daemon import Daemon
from aloud.email_bridge import MailRelay
from aloud.hooks import event_hook, prompt_hook
from aloud.registry import Registry


def config(mailer: Path) -> Config:
    return Config(
        attention_email_from="alerts@example.org",
        attention_email_to="owner@example.org",
        attention_email_mailer=str(mailer),
    )


def daemon(paths, cfg):
    paths.ensure_runtime_dirs()
    paths.config.write_text(json.dumps(asdict(cfg)))
    player = Mock()
    player.is_playing.return_value = False
    return Daemon(paths=paths, config=cfg, synthesizer=Mock(), player=player)


def arm(paths, sid="sid-a"):
    return prompt_hook({"session_id": sid, "prompt": "aloud notify on"}, paths)


def alert(paths, sid="sid-a", kind="question", **extra):
    fields = {
        "question": {"tool_name": "AskUserQuestion", "tool_input": {"question": "Secret project?"}},
        "blocked": {"hook_event_name": "StopFailure", "error": "db password=example"},
        "permission": {"hook_event_name": "PermissionRequest", "command": "private-tool"},
        "plan": {"tool_name": "ExitPlanMode", "tool_input": {"plan": "private plan"}},
        "completion": {"hook_event_name": "Stop", "last_assistant_message": "Private completion."},
    }
    return event_hook(
        {"source": "Claude", "session_id": sid, **fields[kind], **extra}, paths
    )


def wait_for(predicate):
    end = time.monotonic() + 3
    while not predicate() and time.monotonic() < end:
        time.sleep(0.005)
    assert predicate()


@pytest.mark.parametrize("kind", ["question", "plan", "permission", "blocked"])
def test_real_local_mailer_receives_only_fixed_metadata(isolated_env, tmp_path, kind):
    sink = tmp_path / "fake-mailer"
    sink.write_text(
        "#!/bin/sh\n"
        'test "$#" = 4 && test "$1" = -oi && test "$2" = -f && '
        'test "$3" = alerts@example.org && test "$4" = -t || exit 2\n'
        'cat > "$0.part" && mv "$0.part" "$0.sent"\n'
    )
    sink.chmod(0o700)
    app = daemon(isolated_env, config(sink))
    assert "category-only" in arm(isolated_env)["reason"]
    assert alert(isolated_env, kind=kind, project="SecretProject") == "sid-a"
    app.handle("speak sid-a")
    wait_for(lambda: Path(f"{sink}.sent").is_file())
    msg = BytesParser(policy=policy.default).parsebytes(Path(f"{sink}.sent").read_bytes())
    assert msg["From"] == "alerts@example.org" and msg["To"] == "owner@example.org"
    assert msg["Subject"] == f"[Aloud attention] {kind}"
    descriptions = {
        "question": "has a question.", "plan": "has a plan for review.",
        "permission": "needs permission.", "blocked": "is blocked.",
    }
    assert msg.get_content().rstrip() == (
        f"Claude {descriptions[kind]} Open the original session on your Mac."
    )
    assert set(msg.keys()) == {
        "From", "To", "Subject", "Content-Type", "Content-Transfer-Encoding", "MIME-Version",
    }
    for secret in ("sid-a", "SecretProject", "Secret project", "private", "password"):
        assert secret not in msg.as_string()
    app.player.play.assert_called_once()


def test_defaults_and_ordinary_arming_never_send(isolated_env, tmp_path, monkeypatch):
    cfg = config(tmp_path / "mailer")
    app = daemon(isolated_env, Config())
    assert app.mail is None
    assert "not enabled" in arm(isolated_env)["reason"]
    assert not app.registry.is_armed("sid-a")
    app = daemon(isolated_env, cfg)
    sent = Mock()
    monkeypatch.setattr(app.mail, "_send", sent)
    assert alert(isolated_env) is None
    prompt_hook({"session_id": "sid-a", "prompt": "aloud on"}, isolated_env)
    assert alert(isolated_env) == "sid-a"
    app.handle("speak sid-a")
    assert app.registry.email_notice("sid-a") is None
    arm(isolated_env)  # rearming must not release an old record
    app.handle("speak sid-a")
    assert app.registry.email_notice("sid-a") is None
    alert(isolated_env, kind="completion")
    app.handle("speak sid-a")
    assert not app.mail._active
    sent.assert_not_called()


def test_bounded_failure_dedup_and_revocation(isolated_env, tmp_path, monkeypatch):
    app = daemon(isolated_env, config(tmp_path / "fake-mailer"))
    entered, finish = threading.Event(), threading.Event()
    calls = []

    def stalled(kind, source):
        calls.append((kind, source))
        entered.set()
        assert finish.wait(3)
        raise subprocess.TimeoutExpired("mailer", 5)

    monkeypatch.setattr(app.mail, "_send", stalled)
    arm(isolated_env)
    assert alert(isolated_env) == "sid-a"
    app.handle("speak sid-a")
    assert entered.wait(1)
    assert app.player.play.call_count == 1  # playback ran before mailer returned
    assert alert(isolated_env) is None  # duplicate from the event path
    app.handle("speak sid-a")  # duplicate daemon command
    app.handle("repeat")
    assert not app.mail._pending
    for i in range(19):
        sid = f"sid-{i}"
        arm(isolated_env, sid)
        alert(isolated_env, sid=sid)
        app.handle(f"speak {sid}")
        if i % 2:
            app.registry.disarm(sid)
        else:
            arm(isolated_env, sid)  # new arm epoch, old queued notice must drop
    assert len(app.mail._pending) == 16
    finish.set()
    wait_for(lambda: not app.mail._active)
    assert calls == [("question", "Claude")]


def test_transcript_event_and_unknown_source(isolated_env, tmp_path, monkeypatch):
    cfg = config(tmp_path / "fake-mailer")
    app = daemon(isolated_env, cfg)
    done = threading.Event()
    calls = []

    def send(kind, source):
        calls.append((kind, source))
        done.set()

    monkeypatch.setattr(app.mail, "_send", send)
    transcript = tmp_path / "log.jsonl"
    transcript.touch()
    app.registry.arm("s", str(transcript), email=True)
    event = normalize_attention_event(
        {"session_id": "s", "source": "private-source", "hook_event_name": "StopFailure"}
    )
    monkeypatch.setattr("aloud.registry.attention_events_from_transcript", lambda *a, **k: [event])
    app.poll_transcripts()
    assert done.wait(1)
    app.poll_transcripts()
    wait_for(lambda: not app.mail._active)
    assert calls == [("blocked", "Agent")]
    prompt_hook({"session_id": "s", "prompt": "aloud on"}, isolated_env)
    assert Registry(isolated_env).is_armed("s")
    assert not Registry(isolated_env).email_arm("s")


@pytest.mark.parametrize(
    "setting",
    [
        {"attention_email_to": "one@example.org,two@example.org"},
        {"attention_email_to": "-flag@example.org"},
        {"attention_email_from": "evil\nBcc: other@example.org"},
        {"attention_email_from": None},
        {"attention_email_mailer": "relative-mailer"},
    ],
)
def test_invalid_config_fails_closed(setting):
    assert not MailRelay.configured(replace(config(Path("/local/mailer")), **setting))

def test_disarm_after_final_check_cannot_recall_claim(isolated_env, tmp_path, monkeypatch):
    app = daemon(isolated_env, config(tmp_path / "fake-mailer"))
    claimed, proceed = threading.Event(), threading.Event()
    real_read = app.registry.email_arm
    calls = []

    def paused_final_read(sid):
        grant = real_read(sid)
        if threading.current_thread() is not threading.main_thread():
            claimed.set()
            assert proceed.wait(3)
        return grant

    arm(isolated_env)
    alert(isolated_env)
    monkeypatch.setattr(app.registry, "email_arm", paused_final_read)
    monkeypatch.setattr(app.mail, "_send", lambda *args: calls.append(args))
    app.handle("speak sid-a")
    assert claimed.wait(1)
    app.registry.disarm("sid-a")
    proceed.set()
    wait_for(lambda: not app.mail._active)
    assert calls == [("question", "Claude")]  # allowed: worker already observed the old grant
