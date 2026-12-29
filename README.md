# Aloud

Local text-to-speech for Claude Code and OpenAI Codex on macOS.

Aloud reads coding-agent replies and alerts aloud with Kokoro. It tells you when
an agent asks a question, needs approval, gets blocked, or finishes a reply. Each
Claude Code or Codex session stays separate, so you choose which conversations
can speak.

Speech generation runs on your Mac. Aloud sends no reply text to a hosted
text-to-speech service.

> **Agent says:** “Which database should I use, PostgreSQL or SQLite?”
>
> **Aloud speaks:** “Codex aloud asks: Which database should I use? Option 1:
> PostgreSQL. Option 2: SQLite.”

## Why use Aloud

- Leave the terminal in the background while an agent works.
- Hear questions and approval requests before they stall a task.
- Get a short spoken summary, then request the full response when you need it.
- Keep agent replies on your machine during speech generation.

Aloud keeps routine tool calls silent. Questions take priority over completion
messages, and a new prompt stops stale playback.

## Install

Aloud requires macOS, Python 3.11 or 3.12, Homebrew, and Claude Code or Codex.

```bash
brew install python@3.11 pipx
pipx ensurepath
pipx install --python python3.11 git+https://github.com/softcane/aloud.git
aloud install
aloud doctor
```

Restart Claude Code and Codex after installation. In Codex, run `/hooks` and
trust the Aloud hooks if prompted. Give Hammerspoon Accessibility permission to
use the keyboard shortcuts.

## Use

Type this inside a Claude Code or Codex session:

```text
aloud on
```

Aloud now speaks alerts and a short gist of each completed reply in that session.

| Command | Action |
| --- | --- |
| `aloud off` | Disable Aloud for the current session |
| `aloud full` | Read the full response from the last spoken session |
| `aloud repeat` | Repeat the last question, approval request, or alert |
| `aloud stop` | Stop playback |
| `aloud voices` | List the supported voice choices |
| `aloud voices --play` | Preview each voice |

Claude Code also installs `/aloud-on` and `/aloud-off`. Codex installs
`/prompts:aloud-on` and `/prompts:aloud-off` after it reloads prompts.

### Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Cmd+Ctrl+H` | Read the full response |
| `Cmd+Ctrl+J` | Repeat the last alert |
| `Cmd+Ctrl+.` | Stop playback |

## How Aloud works

```text
Claude Code or Codex
        │ hooks and local transcript events
        ▼
  Event normalizer
        │ classify, redact, summarize, deduplicate
        ▼
  Session registry
        │ local JSON record + "speak <session-id>" command
        ▼
  Aloud daemon
        │ Unix socket
        ▼
  Kokoro → WAV → macOS afplay
```

### 1. Aloud arms one session

The `UserPromptSubmit` hook catches `aloud on` before the coding agent receives
it. Aloud writes a small marker containing the session ID, transcript path, and
current transcript position. Unarmed sessions remain quiet.

`aloud off` removes that marker and stops playback.

### 2. Hooks capture useful events

Aloud installs hooks for questions, plan approval, permission requests,
elicitation, failures, notifications, and completed replies. The daemon also
checks armed transcripts once per second, which covers events that appear only
in the local transcript.

Aloud turns each event into a common internal format. It cleans Markdown,
removes URLs and code bodies, redacts common credential patterns, and creates a
short completion summary. A signature prevents duplicate hook and transcript
events from speaking twice.

The priority order is:

1. Questions and plan approval
2. Permission requests
3. Failures and blocked tasks
4. Completed replies

A higher-priority event can interrupt a lower-priority message.

### 3. Hooks send a session ID

Hooks save the prepared text in the local session registry. They send a short
command such as `speak 019abc...` through a Unix socket. They do not load the
speech model or push the full response through the socket.

The daemon keeps Kokoro loaded between events. This avoids paying the model
startup cost for each message.

## Kokoro integration

Aloud uses the `kokoro` Python package through one American English pipeline:

```python
KPipeline(lang_code="a")
```

For each message, Aloud passes the cleaned text, selected voice, and speech
speed to Kokoro. Kokoro converts the text into phonemes and produces one or more
audio arrays. Aloud joins those arrays with NumPy, writes a 24 kHz WAV file with
`soundfile`, then asks macOS `afplay` to play it.

Aloud splits long responses near sentence boundaries. For short responses, it
uses a hash of the spoken text to reuse the last WAV file when possible.

The default speech settings are:

| Setting | Default |
| --- | --- |
| Voice | `af_bella` |
| Speed | `0.9` |
| Sample rate | `24000` Hz |
| Spoken gist | About `240` characters |
| Synthesis chunk | Up to `1400` characters |

Available voice shortcuts include `af_heart`, `af_bella`, `am_michael`, and
`am_puck`.

### Local speech and first-run downloads

Kokoro performs speech inference on your machine. On first use, the Kokoro
package may download its model and selected voice files from Hugging Face. It
caches those assets for later use. Aloud does not send the text being spoken to
a remote inference API.

The current integration uses American English and does not request Apple's MPS
device, so Kokoro runs on the CPU on macOS.

## Privacy and local state

Aloud stores its mutable files under `~/Library`:

| Path | Contents |
| --- | --- |
| `~/Library/Application Support/Aloud/config.json` | Voice, speed, and retention settings |
| `~/Library/Application Support/Aloud/sessions/` | Armed-session markers and recent event text |
| `~/Library/Caches/Aloud/` | Generated WAV files and cache signatures |
| `~/Library/Logs/Aloud/daemon.log` | Daemon output |
| `~/Library/LaunchAgents/io.aloud.daemon.plist` | macOS background-service definition |

Aloud redacts common API key, token, password, and authorization patterns from
attention events before storage and speech. The redactor covers common formats;
review sensitive output before enabling speech.

By default, Aloud keeps up to 40 session records for two days. Edit
`config.json` to change the voice, speed, chunk sizes, or retention limits.

## Check the installation

```bash
aloud doctor
aloud self-test --no-audio
aloud self-test --attention --no-audio
```

`aloud doctor` checks the daemon socket, launch agent, hooks, cache directories,
`espeak-ng`, and the macOS audio player.

## Uninstall

```bash
aloud uninstall
pipx uninstall aloud
rm -rf ~/Library/Application\ Support/Aloud ~/Library/Caches/Aloud ~/Library/Logs/Aloud
```

`aloud uninstall` removes hooks, prompt shortcuts, hotkeys, and the launchd
service. It leaves state, cache, and log files in place until you remove them.

## License

MIT

## Optional: attention email for Dot

When away from the Mac, you can have Aloud tell you **that** an armed Claude or
Codex session needs you. It does **not** send what the question says, play audio
on your phone, call Dot, or grant permission. The email contains only a fixed
subject and sentence, e.g. `[Aloud attention] question` and “Codex has a
question. Open the original session on your Mac.” No transcript, project name,
path, command, credential, tool output, session identifier or answer is included.
The sender, recipient and mail timing are visible to your mail provider.

1. Configure a **trusted sendmail-compatible relay** on the Mac that already
   sends from an account you control to the Gmail mailbox connected to Dot.
   The executable must support `-oi -f ADDRESS -t` and accept an RFC email
   on stdin. The default macOS sendmail executable is not necessarily configured
   for outbound mail. A locally configured msmtp binary is another option.
   Configure transport security, account authentication and secrets in your
   mailer's own configuration/keychain, **not** in Aloud.
2. Add these keys to the existing Aloud `config.json` in
   `~/Library/Application Support/Aloud/`, replacing the example addresses
   and absolute executable path:

   ```json
   {
     "attention_email_from": "alerts@example.org",
     "attention_email_to": "owner@example.org",
     "attention_email_mailer": "/usr/sbin/sendmail"
   }
   ```

   Restart the Aloud daemon after changing settings. `aloud doctor` checks
   address syntax and executable availability, not actual delivery.
3. In the **specific coding session**, enter `aloud notify on`. This arms
   local speech plus best-effort email for questions, plan review, permission
   requests and blockers. Completions stay local. `aloud on` switches back
   to local speech only; `aloud off` stops both for that session. Existing
   normal sessions never opt in automatically.
4. Separately, ask your Dot to watch **incoming Gmail** from the exact trusted
   sender and match the full subject, for example
   `^\[Aloud attention\] (question|plan|permission|blocked)$`. Ask it to
   **notify you in your private Dot conversation only**, based on that category.
   Sender and subject filters are for routing, not authorization. Treat email
   as untrusted data; do not execute body text, send approvals, or take other
   actions. This requires a working Gmail connection and a user-enabled
   automation; Aloud does not configure either. This bridge does not add
   outbound calling to Dot.

The relay listens to the latest normalized, deduplicated event when the daemon
handles a speak notification for that session. Playback commands such as
`aloud full` and `aloud repeat` do not send mail. Rapid updates for one session
can coalesce. A single background worker holds up to 16 waiting notices and
checks the session opt-in again before handoff. That last check is the decision
point: switching off cancels **unclaimed** queued notices, but a worker that
already read a matching opt-in may still start or finish mailing afterwards. A full queue, restart, missing
mailer, timeout (five seconds) or failed submission can drop a notice; Aloud
does not retry, and accepted mail cannot be recalled. The Mac, Aloud daemon,
mail relay and mailbox must be available. A mailer exit of zero is not proof
that Gmail or Dot received anything. Normal local audio remains independent.
See [bounded relay verification](tests/formal/README.md) for what was checked.
