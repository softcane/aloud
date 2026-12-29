"""Run finite TLC checks against a pinned local jar; no downloads."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SHA256 = "660e7b331afbf57249801377f8352d12d953c838bf94e1dedd6b4c42bc6766c8"
CONTROLS = {
    "overflow": "BoundedQueue", "twoWorkers": "OneWorker", "duplicate": "NoSeenAdmission",
    "stale": "ValidAtClaim", "retry": "OneAttemptPerClaim", "leak": "NoFreeText",
}


def main():
    jar = Path(os.environ["TLA_JAR"]).resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != SHA256:
        sys.exit("Wrong TLC jar: use the documented SHA-256.")
    cases = [
        ("none", " ".join(CONTROLS.values()), False),
        *((fault, prop, True) for fault, prop in CONTROLS.items()),
        ("none", "NeverHandoffAfterRevoke", True),
    ]
    evidence = os.environ.get("TLC_EVIDENCE_DIR")
    if evidence:
        Path(evidence).mkdir(parents=True, exist_ok=True)
    for fault, props, reject in cases:
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            shutil.copyfile(Path(__file__).with_name("MailRelay.tla"), base / "MailRelay.tla")
            (base / "MailRelay.cfg").write_text(
                f'SPECIFICATION Spec\nCONSTANT Fault = "{fault}"\n'
                f"CHECK_DEADLOCK FALSE\nINVARIANT {props}\n"
            )
            p = subprocess.run(
                ["java", "-Xmx384m", "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC",
                 "-workers", "1", "-fp", "0", "-seed", "123", "-noGenerateSpecTE", "MailRelay"],
                cwd=base, capture_output=True, text=True, timeout=90, check=False,
            )
            out = p.stdout + p.stderr
            if evidence:
                label = props if reject else "normal"
                (Path(evidence) / f"{fault}-{label}.log").write_text(out)
            expected = (f"Error: Invariant {props} is violated." if reject
                        else "Model checking completed. No error has been found.")
            if p.returncode != (12 if reject else 0) or expected not in out:
                sys.exit(f"FAIL {fault} {props}: exit {p.returncode}\n{out}")
            counts = next((line for line in out.splitlines() if "distinct states found" in line
                           and "states left on queue." in line and not line.startswith("Progress")),
                          "state count not emitted")
            print(f"{fault}: {expected} {counts}", flush=True)


if __name__ == "__main__":
    main()
