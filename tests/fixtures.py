import os
import shutil
import subprocess
import re
import tempfile
from argparse import Namespace
import unittest
from unittest import mock

from agent_harness.fetch import Checkout, FetchError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "examples", "profile")


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class FakeFetcher:
    """Serves prepared local folders as checkouts: repos maps owner/repo to (folder, head commit)."""

    def __init__(self, repos=None):
        self.repos = repos or {}
        self.calls = []

    def checkout(self, remote, sha=""):
        self.calls.append((remote.repo, sha))
        if remote.repo not in self.repos:
            raise FetchError(f"no such repo {remote.repo}")
        root, head = self.repos[remote.repo]
        return Checkout(root, sha or head)

    def close(self):
        pass


def make_tree(base, files):
    for rel, text in files.items():
        write(os.path.join(base, rel), text)
    return base


def make_home(base, name="home"):
    """A throwaway HOME with a code checkout named `demo` and a bot folder."""
    home = os.path.join(base, name)
    repo = os.path.join(home, "code", "demo")
    os.makedirs(repo)
    subprocess.run(["git", "init", "-q", repo], check=True)
    subprocess.run(["git", "-C", repo, "remote", "add", "origin", "https://example.invalid/o/demo.git"], check=True)
    write(os.path.join(home, "bot", "brief.md"), "Load ~/.agents/AGENTS.md before answering.\n")
    write(os.path.join(home, "bot", "policy.md"), "Be careful.\n")
    write(os.path.join(home, "bot", ".env"), "TOKEN=abc\n")
    write(os.path.join(home, "bot", "logs", "run.log"), "log\n")
    return home


class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = make_home(self.tmp.name)
        self.profile_dir = os.path.join(self.home, ".agent-profile")
        shutil.copytree(EXAMPLE, self.profile_dir, symlinks=True)
        self.profile_file = os.path.join(self.profile_dir, "profile.json")
        self.repo = os.path.join(self.home, "code", "demo")
        patcher = mock.patch.dict(os.environ, {"HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def apply(self):
        from agent_harness.apply import run

        return run(self.profile_file, self.home)

    def check(self):
        from agent_harness import check

        return {r.name: r for r in check.run(self.profile_file, self.home)}


def setup_args(profile, **kw):
    base = dict(profile=profile, answers=None, edit=None, import_source=None, force=False, no_apply=False, answers_template=None)
    base.update(kw)
    return Namespace(**base)


class Script:
    """Answers prompts by regex, in order; a prompt no remaining rule matches gets Enter. Keeps a transcript."""

    def __init__(self, *rules):
        self.rules = list(rules)
        self.transcript = []
        self._shown = ""

    def out(self, text="", **_):
        self._shown += text + "\n"
        print(text)

    def __call__(self, prompt):
        answer = ""
        shown, self._shown = self._shown + prompt, ""
        for i, (rx, reply) in enumerate(self.rules):
            if re.search(rx, shown):
                answer = reply
                del self.rules[i]
                break
        self.transcript.append(prompt + (answer if isinstance(answer, str) else type(answer).__name__))
        if not isinstance(answer, str):
            raise answer
        return answer


def write_json(path, data):
    import json

    write(path, json.dumps(data))
    return path


def run_setup_quiet(args, home, **kw):
    import contextlib
    import io

    from agent_harness.setup import run_setup

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = run_setup(args, home, out=getattr(kw.get("input_fn"), "out", print), **kw)
    return code, buf.getvalue()
