import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace

from agent_harness import probe
from agent_harness.profile import load
from fixtures import write, write_json


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        self.profile = os.path.join(self.home, ".agent-profile")
        write(os.path.join(self.profile, "probe", "questions.md"), "1. Where do notes go?\n")
        write(os.path.join(self.profile, "probe", "key.md"), "answer key\n")
        write_json(os.path.join(self.profile, "profile.json"), {"version": 1, "probe": {"questions": "probe/questions.md", "key": "probe/key.md"}})
        self.checkout = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.checkout)
        self.calls = []

    def runner(self, argv, **kw):
        self.calls.append((argv, kw["cwd"]))
        return SimpleNamespace(returncode=0, stdout=f"answer from {argv[0]}\n", stderr="")

    def load(self):
        return load(os.path.join(self.profile, "profile.json"), self.home)

    def test_runs_each_available_cli_from_the_checkout_and_saves_answers(self):
        which = lambda name: "/bin/" + name if name == "claude" else None
        saved, skipped, note = probe.run(self.load(), self.checkout, which=which, runner=self.runner, home=self.home)
        self.assertEqual(self.calls, [(["claude", "-p", "1. Where do notes go?\n"], self.checkout)])
        [(name, path)] = saved
        self.assertEqual(name, "claude")
        self.assertTrue(path.startswith(os.path.join(self.profile, "probe-runs")))
        with open(path) as f:
            self.assertEqual(f.read(), "answer from claude\n")
        self.assertEqual(len(skipped), 1)
        self.assertIn("cursor-agent not found", skipped[0])
        self.assertIn(os.path.join(self.profile, "probe", "key.md"), note)

    def test_warns_when_the_key_is_reachable_from_the_hub(self):
        os.makedirs(self.home, exist_ok=True)
        os.symlink(os.path.join(self.profile, "probe"), os.path.join(self.home, ".agents"))
        *_, note = probe.run(self.load(), self.checkout, which=lambda n: "/bin/" + n, runner=self.runner, home=self.home)
        self.assertIn("reachable under ~/.agents", note)

    def test_dry_run_runs_nothing_and_a_missing_probe_section_is_an_error(self):
        saved, _, _ = probe.run(self.load(), self.checkout, dry_run=True, which=lambda n: "/bin/" + n, runner=self.runner)
        self.assertEqual(self.calls, [])
        self.assertEqual(len(saved), 2)
        write_json(os.path.join(self.profile, "profile.json"), {"version": 1})
        with self.assertRaises(probe.ProbeError):
            probe.run(self.load(), self.checkout)


if __name__ == "__main__":
    unittest.main()
