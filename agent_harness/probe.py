import os
import shlex
import shutil
import subprocess
import time

CLIS = {"claude": ["claude", "-p"], "cursor": ["cursor-agent", "-p"]}


class ProbeError(Exception):
    pass


def _read(path):
    with open(path) as f:
        return f.read()


def run(p, checkout, harnesses=None, out_dir="", timeout=300, dry_run=False, which=shutil.which, runner=subprocess.run, home=""):
    # The key is never read here: scoring is manual, and the key must stay outside ~/.agents.
    if p.probe is None:
        raise ProbeError("profile.json has no probe section (probe.questions, probe.key)")
    if not os.path.isfile(p.probe.questions):
        raise ProbeError(f"questions file {p.probe.questions} not found")
    if not os.path.isdir(checkout):
        raise ProbeError(f"checkout {checkout} is not a folder")
    names = harnesses or list(CLIS)
    unknown = [h for h in names if h not in CLIS]
    if unknown:
        raise ProbeError(f"unknown harness {', '.join(unknown)}; known: {', '.join(CLIS)}")
    out_dir = out_dir or p.probe.out_dir or os.path.join(p.base, "probe-runs")
    question = _read(p.probe.questions)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    saved, skipped = [], []
    for name in names:
        argv = CLIS[name]
        if not which(argv[0]):
            skipped.append(f"{name}: {argv[0]} not found on PATH")
            continue
        if dry_run:
            saved.append((name, f"would run: {shlex.join(argv)} <questions> (cwd {checkout})"))
            continue
        try:
            done = runner([*argv, question], cwd=checkout, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            skipped.append(f"{name}: {e}")
            continue
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{stamp}-{name}.md")
        with open(path, "w") as f:
            f.write(done.stdout if done.returncode == 0 else f"[exit {done.returncode}]\n{done.stdout}\n{done.stderr}")
        saved.append((name, path))
    key_note = ""
    if p.probe.key:
        hub = os.path.realpath(os.path.join(home, ".agents")) if home else ""
        inside = hub and os.path.realpath(p.probe.key).startswith(hub + os.sep)
        key_note = f"Score each answer by hand against {p.probe.key}" + (" (WARNING: that file is reachable under ~/.agents)" if inside else "")
    return saved, skipped, key_note
