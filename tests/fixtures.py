import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "examples", "profile")


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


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
