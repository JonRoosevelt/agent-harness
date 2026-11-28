import contextlib
import io
import os
import shutil
import unittest
from unittest import mock

from agent_harness import check, cli, hooks
from fixtures import SandboxTest, write


class CheckTest(SandboxTest):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(hooks, "_found", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.apply()

    def statuses(self, status):
        return sorted(n for n, r in self.check().items() if r.status == status)

    def test_clean_profile_has_no_failures_and_skips_the_missing_t3_mirror(self):
        self.assertEqual(self.statuses("FAIL"), [])
        self.assertEqual(self.statuses("WARN"), [])
        self.assertIn("Antigravity T3 mirror rules link", self.statuses("SKIP"))

    def test_broken_harness_link_fails(self):
        os.unlink(os.path.join(self.home, ".codex", "AGENTS.md"))
        self.assertEqual(self.statuses("FAIL"), ["Codex reads AGENTS.md (~/.codex/AGENTS.md)"])

    def test_missing_checkout_skips_repo_checks(self):
        shutil.rmtree(self.repo)
        results = self.check()
        self.assertEqual([r.status for n, r in results.items() if n.startswith("demo: .artifacts links")], ["SKIP"])
        self.assertEqual(self.statuses("FAIL"), [])

    def test_missing_artifacts_link_and_personal_files_in_checkout_fail(self):
        os.unlink(os.path.join(self.repo, ".artifacts"))
        write(os.path.join(self.repo, ".cursor", "rules", "mine.mdc"), "x")
        failed = self.statuses("FAIL")
        self.assertIn("demo: every worktree has .artifacts and no old .claude links", failed)
        self.assertTrue(any(n.startswith("demo: no personal rules") for n in failed))

    def test_old_claude_notes_link_fails_until_apply_drops_it(self):
        os.makedirs(os.path.join(self.repo, ".claude"))
        os.symlink(os.path.join(self.home, ".agents", "projects", "demo", "README.md"), os.path.join(self.repo, ".claude", "README.md"))
        self.assertIn("demo: every worktree has .artifacts and no old .claude links", self.statuses("FAIL"))
        self.apply()
        self.assertEqual(self.statuses("FAIL"), [])

    def test_duplicate_skill_name_and_unbacked_skill_warn(self):
        write(os.path.join(self.repo, ".agents", "skills", "my-skill", "SKILL.md"), "x")
        write(os.path.join(self.home, ".agents", "skills", "loose", "SKILL.md"), "x")
        os.symlink(os.path.join(self.home, ".agents", "skills", "loose"), os.path.join(self.home, ".claude", "skills", "loose"))
        warned = self.check()
        self.assertEqual(warned["no skill name exists both in the hub and in a checkout"].status, "WARN")
        self.assertIn("loose", warned["every linked skill is in git or in the profile"].detail)
        self.assertEqual(self.statuses("FAIL"), [])

    def test_stale_path_and_probe_key_fail(self):
        write(os.path.join(self.profile_dir, "skills", "my-skill", "notes.md"), "see .claude/notes here")
        write(os.path.join(self.profile_dir, "memory", "demo", "key.md"), "Probe answer key")
        failed = self.statuses("FAIL")
        self.assertIn("no stale notes paths in skills, memory or notes", failed)
        self.assertIn("probe answer key is not reachable under ~/.agents", failed)

    def test_broken_memory_link_fails(self):
        os.unlink(os.path.join(self.profile_dir, "memory", "demo", "note.md"))
        self.assertIn("every demo/MEMORY.md link resolves", self.statuses("FAIL"))

    def test_bot_brief_must_load_the_hub_and_missing_bot_skips(self):
        write(os.path.join(self.home, "bot", "brief.md"), "nothing here\n")
        self.assertIn("bot brief loads ~/.agents/AGENTS.md", self.statuses("FAIL"))
        os.unlink(os.path.join(self.home, "bot", "brief.md"))
        self.assertIn("bot brief loads ~/.agents/AGENTS.md", self.statuses("SKIP"))

    def test_hand_edited_hooks_json_fails_until_reapplied(self):
        write(os.path.join(self.home, ".cursor", "hooks.json"), "{}")
        self.assertIn("~/.cursor/hooks.json matches the profile (rerun apply)", self.statuses("FAIL"))
        self.apply()
        self.assertEqual(self.statuses("FAIL"), [])

    def test_cli_exit_code_follows_fail(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["check", "--profile", self.profile_dir]), 0)
            os.unlink(os.path.join(self.home, ".codex", "AGENTS.md"))
            self.assertEqual(cli.main(["check", "--profile", self.profile_dir]), 1)

    def test_format(self):
        self.assertEqual(check.format_result(check.Result("SKIP", "x", "why")), "SKIP  x (why)")


if __name__ == "__main__":
    unittest.main()
