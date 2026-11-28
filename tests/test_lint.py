import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import privacy_lint  # noqa: E402
from fixtures import write  # noqa: E402

FAKE_TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
BAD_LINES = {
    "home path": "see " + "/Us" + "ers/jane/work",
    "email": "mail jane@corp" + ".test",
    "Slack, Jira or Notion URL": "https://acme." + "slack.com/archives/x",
    "Slack-style ID": "channel C0" + "1ABCDEFG",
    "ticket key": "fixes ACME" + "-1234",
    "token": "token " + FAKE_TOKEN,
}
GOOD_LINES = ["/Us" + "ers/example/code", "/home/" + "you/x", "mail a@example.com", "UTF-8 and SHA-256", "git@github.com:o/r.git",
              "Co-Authored-By: Claude <noreply@anthropic.com>", "https://example.invalid/page", "TICKET-123 stays", "CONSTANT_NAME_HERE"]


class LintTest(unittest.TestCase):
    def test_each_generic_shape_is_flagged(self):
        for kind, line in BAD_LINES.items():
            self.assertIn(kind, [k for k, _ in privacy_lint.generic_findings(line)], line)

    def test_placeholders_and_allowed_shapes_pass(self):
        for line in GOOD_LINES:
            self.assertEqual(list(privacy_lint.generic_findings(line)), [], line)

    def test_allow_marker_skips_a_line(self):
        self.assertEqual(privacy_lint.scan_text("f", BAD_LINES["email"] + "  # privacy-lint: allow", []), [])


class RepoLintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        write(os.path.join(self.repo, "ok.md"), "nothing personal\n")
        self.patterns = os.path.join(self.tmp.name, "patterns.txt")
        write(self.patterns, "# private\nacme corp\nsecretword\n")

    def lint(self, *extra):
        return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "privacy_lint.py"), "--root", self.repo, "--no-history", *extra],
                              capture_output=True, text=True)

    def test_clean_repo_passes_and_untracked_files_are_scanned(self):
        self.assertEqual(self.lint().returncode, 0)
        write(os.path.join(self.repo, "new.md"), BAD_LINES["email"] + "\n")
        done = self.lint()
        self.assertEqual(done.returncode, 1)
        self.assertIn("new.md:1: email", done.stdout)

    def test_private_patterns_come_from_the_untracked_file(self):
        write(os.path.join(self.repo, "doc.md"), "Written at Acme Corp today\n")
        self.assertEqual(self.lint().returncode, 0)
        done = self.lint("--patterns", self.patterns)
        self.assertEqual(done.returncode, 1)
        self.assertIn("private pattern: Acme Corp", done.stdout)

    def test_commit_messages_are_scanned(self):
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "work for secretword"], check=True)
        done = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "privacy_lint.py"), "--root", self.repo, "--patterns", self.patterns],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("commit", done.stdout)

    def test_pre_push_hook_runs_the_lint_with_the_patterns_file(self):
        done = self.lint("--install-pre-push", "--patterns", self.patterns)
        self.assertEqual(done.returncode, 0, done.stderr)
        hook = os.path.join(self.repo, ".git", "hooks", "pre-push")
        self.assertTrue(os.access(hook, os.X_OK))
        self.assertEqual(subprocess.run([hook], capture_output=True).returncode, 0)
        write(os.path.join(self.repo, "doc.md"), "secretword\n")
        self.assertEqual(subprocess.run([hook], capture_output=True).returncode, 1)


if __name__ == "__main__":
    unittest.main()
