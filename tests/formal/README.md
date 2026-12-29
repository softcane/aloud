# What can happen between an alert and the mail handoff?

In MailRelay.tla, TLC exhaustively interleaves opt-in, off/re-arm, reading
a notice, admitting it under the lock, taking work, the final generation
check, handing off and seeing an ambiguous failure. A synthetic notice ID
represents an (arm generation, local dedupe key) pair. There is one session,
two fresh arm generations and three keys per generation. Queue capacity is
1 (real: 16); recent-key window is 2 (real: 256), so saturation and
eviction are possible. Only one of two possible worker slots is normally
enabled; the second makes a broken-worker control testable.

Run on Java 21 with the official [TLA+ tools v1.8.0 jar](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0)
(digest checked by the script; no automatic download or JAR substitution):

    TLA_JAR=/absolute/path/to/tla2tools.jar python3 tests/formal/check.py

Set TLC_EVIDENCE_DIR to a fresh directory to keep the raw checker logs.
A successful normal search must exhaust its queue; each deliberate mutation
must produce its named violation, not just any nonzero exit.

| Property | Mutation the checker must detect |
| --- | --- |
| BoundedQueue | Admit while the queue is full. |
| OneWorker | Let a second worker take a notice while the first is busy. |
| NoSeenAdmission | Accept a duplicate still in the recent-key window. |
| ValidAtClaim | Accept a notice whose generation no longer matches at the worker's last opt-in check. |
| OneAttemptPerClaim | Retry an ambiguous handoff without a new admitted notice. |
| NoFreeText | Add a free-text field to the outgoing event-derived payload. |

The **unmodified** model must also refute NeverHandoffAfterRevoke: the worker
can check consent, the user disarm, then the mailer start. This is a permitted
in-flight race. There is no global exactly-once promise: a new admission
after deduplication-window eviction or daemon restart is beyond the
per-claim guarantee. External mailers can queue/retry independently.

**Connection to Python:** tests/test_email_bridge.py exercises the actual
bounded queue and generation checks with a blocked worker, revoke/re-arm,
duplicate notifications, timeout and independent playback. A controlled
thread interleaving reproduces the allowed post-check revocation race. A
real local executable captures RFC messages; tests check fixed fields/body
and that no event text or raw identifiers are present. These are focused
cross-checks, not an automatic refinement proof of Python by TLA+.

**Assumptions and exclusions:** one daemon, trusted local filesystem,
fresh opt-in identifiers, trusted configured mailer and configuration.
The model excludes filesystem corruption, clock/deadline guarantees,
agent classification accuracy, independent MTA retries, Gmail routing,
phone notifications and attacks on the local machine. Deadlock checking
is disabled: dropping work or staying idle is intentional. No liveness,
unbounded-state, delivery or macOS integration proof is claimed.
