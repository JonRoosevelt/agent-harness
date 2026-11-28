import json
import os
import shutil
import subprocess
import unittest

from agent_harness import hooks
from agent_harness.profile import load
from fixtures import SandboxTest


class HooksTest(SandboxTest):
    def generated(self):
        return hooks.generate(load(self.profile_file, self.home).cursor_hooks)

    def test_order_is_first_extras_then_builtins_then_last_extras(self):
        events = self.generated()["hooks"]
        self.assertEqual([e["command"] for e in events["sessionStart"]], [
            "/usr/local/bin/example-tool session",
            "./hooks/code-review-graph.sh status",
            "./hooks/shared-instructions.sh",
        ])
        self.assertEqual([e["command"] for e in events["preToolUse"]], [
            "./hooks/rtk-rewrite.sh",
            "/usr/local/bin/example-tool pre",
        ])
        self.assertEqual(events["afterFileEdit"], [
            {"command": "./hooks/code-review-graph.sh update", "matcher": "Write", "timeout": 30},
        ])
        self.assertEqual(self.generated()["version"], 1)

    def test_disabled_integrations_are_left_out(self):
        with open(self.profile_file) as f:
            raw = json.load(f)
        raw["cursor_hooks"].update({"rtk": False, "code_review_graph": False})
        with open(self.profile_file, "w") as f:
            json.dump(raw, f)
        events = self.generated()["hooks"]
        self.assertEqual([e["command"] for e in events["sessionStart"]],
                         ["/usr/local/bin/example-tool session", "./hooks/shared-instructions.sh"])
        self.assertNotIn("afterFileEdit", events)

    def test_apply_replaces_linked_hooks_without_touching_the_profile(self):
        cursor = os.path.join(self.home, ".cursor")
        old = os.path.join(self.profile_dir, "old-hooks")
        os.makedirs(old)
        with open(os.path.join(old, "hooks.json"), "w") as f:
            f.write("old")
        os.makedirs(cursor)
        os.symlink(old, os.path.join(cursor, "hooks"))
        os.symlink(os.path.join(old, "hooks.json"), os.path.join(cursor, "hooks.json"))
        self.apply()
        self.assertFalse(os.path.islink(os.path.join(cursor, "hooks")))
        self.assertFalse(os.path.islink(os.path.join(cursor, "hooks.json")))
        with open(os.path.join(old, "hooks.json")) as f:
            self.assertEqual(f.read(), "old")
        with open(os.path.join(cursor, "hooks.json")) as f:
            self.assertEqual(json.load(f), self.generated())
        script = os.path.join(cursor, "hooks", "shared-instructions.sh")
        self.assertTrue(os.access(script, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", script]).returncode, 0)
        self.assertEqual(self.apply().failed, False)

    @unittest.skipUnless(shutil.which("jq"), "jq needed by the hook")
    def test_session_hook_injects_instructions_and_relinks_notes(self):
        self.apply()
        os.unlink(os.path.join(self.repo, ".artifacts"))
        script = os.path.join(self.home, ".cursor", "hooks", "shared-instructions.sh")
        payload = json.dumps({"workspace_roots": [self.repo]})
        out = subprocess.run([script], input=payload, capture_output=True, text=True, env={**os.environ, "HOME": self.home})
        self.assertIn("Reply tersely", json.loads(out.stdout)["additional_context"])
        self.assertTrue(os.path.islink(os.path.join(self.repo, ".artifacts")))


if __name__ == "__main__":
    unittest.main()
