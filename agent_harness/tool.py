import os
import shlex
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "agent-harness")


def command():
    if os.path.exists(BIN):
        return shlex.quote(BIN)
    return f"{shlex.quote(sys.executable)} -m agent_harness"


def _git(*args):
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return ""
    try:
        out = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return ""
    return out.stdout.strip()


def repo_url():
    return os.environ.get("AGENT_HARNESS_REPO") or _git("remote", "get-url", "origin")


def commit():
    return _git("rev-parse", "--short", "HEAD")
