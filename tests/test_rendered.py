import json
import os
import stat
import unittest

from fixtures import SandboxTest, write, write_json

GEMINI = '{"orca": {"PreInvocation": [{"type": "command", "command": "bash \'$HOME/.gemini/config/hooks/state.sh\'"}]}}\n'
CODEX = 'notify = ["$HOME/.codex/notify.sh"]\n[projects."$HOME/code"]\ntrust_level = "trusted"\n'


class RenderedFilesTest(SandboxTest):
    def adopt(self, **keys):
        with open(self.profile_file) as f:
            raw = json.load(f)
        raw.update(keys)
        write_json(self.profile_file, raw)

    def setUp(self):
        super().setUp()
        write(os.path.join(self.profile_dir, "gemini", "hooks.json"), GEMINI)
        write(os.path.join(self.profile_dir, "codex", "config.toml"), CODEX)
        self.adopt(antigravity_hooks="gemini/hooks.json", codex_config="codex/config.toml")
        self.gemini = os.path.join(self.home, ".gemini", "config", "hooks.json")
        self.codex = os.path.join(self.home, ".codex", "config.toml")

    def read(self, path):
        with open(path) as f:
            return f.read()

    def test_apply_renders_home_into_both_files_and_keeps_codex_private(self):
        self.apply()
        self.assertEqual(self.read(self.gemini), GEMINI.replace("$HOME", self.home))
        self.assertEqual(self.read(self.codex), CODEX.replace("$HOME", self.home))
        self.assertEqual(stat.S_IMODE(os.stat(self.codex).st_mode), 0o600)
        self.assertFalse(os.path.islink(self.gemini))
        again = self.apply().summary()
        self.assertEqual(again.get("update", 0) + again.get("new", 0), 0)

    def test_an_existing_different_file_is_kept_once_as_a_backup(self):
        write(self.gemini, "tool wrote this\n")
        self.apply()
        self.assertEqual(self.read(self.gemini + ".pre-agent-harness"), "tool wrote this\n")
        self.assertEqual(self.read(self.gemini), GEMINI.replace("$HOME", self.home))

    def test_check_passes_then_warns_when_a_tool_rewrites_a_file(self):
        self.apply()
        name = lambda f: f"{f.replace(self.home, '~')} matches the profile"
        results = self.check()
        self.assertEqual(results[name(self.gemini)].status, "PASS")
        write(self.codex, "rewritten\n")
        results = self.check()
        self.assertEqual(results[name(self.codex)].status, "WARN")
        self.assertEqual([n for n, r in results.items() if r.status == "FAIL"], [])
        self.assertEqual(self.apply().failed, False)
        self.assertEqual(self.check()[name(self.codex)].status, "PASS")

    def test_missing_profile_source_is_reported_not_created(self):
        os.unlink(os.path.join(self.profile_dir, "gemini", "hooks.json"))
        lk = self.apply()
        self.assertTrue(lk.failed)
        self.assertFalse(os.path.exists(self.gemini))

    def test_only_enabled_harnesses_are_touched(self):
        self.adopt(harnesses=["claude"])
        self.apply()
        self.assertFalse(os.path.exists(self.gemini))
        self.assertFalse(os.path.exists(self.codex))


if __name__ == "__main__":
    unittest.main()
