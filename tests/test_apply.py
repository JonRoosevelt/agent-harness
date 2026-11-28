import json
import os
import subprocess
import tempfile
import unittest

from agent_harness.apply import run
from agent_harness.profile import ProfileError, load
from fixtures import FakeFetcher

SHA = "0123456789abcdef0123456789abcdef01234567"


def touch(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        self.profile_dir = os.path.join(self.tmp.name, "profile")
        os.makedirs(self.home)
        touch(os.path.join(self.profile_dir, "AGENTS.md"), "x")
        touch(os.path.join(self.profile_dir, "rules", "a.mdc"))
        touch(os.path.join(self.profile_dir, "skills", "mine", "SKILL.md"))
        os.makedirs(os.path.join(self.profile_dir, "projects", "demo"))
        os.makedirs(os.path.join(self.profile_dir, "memory", "demo"))
        self.repo = os.path.join(self.home, "code", "demo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", "https://example.invalid/o/demo.git"], check=True)
        self.profile = {
            "version": 1,
            "instructions": "AGENTS.md",
            "rules": {"dir": "rules", "files": ["rules/a.mdc"]},
            "skills": [
                {"name": "mine", "source": {"kind": "local", "path": "skills/mine"}},
                {"name": "up", "source": {"kind": "github", "repo": "o/r/skills/up", "sha": SHA}},
            ],
            "memory_dir": "memory",
            "projects_dir": "projects",
            "code_roots": [os.path.join(self.home, "code")],
        }

    def write_profile(self):
        path = os.path.join(self.profile_dir, "profile.json")
        with open(path, "w") as f:
            json.dump(self.profile, f)
        return path

    def apply(self, **kw):
        kw.setdefault("fetcher", FakeFetcher())
        return run(self.write_profile(), self.home, **kw)

    def test_links_idempotent_and_missing_github_skill_reported(self):
        lk = self.apply()
        self.assertTrue(os.path.islink(os.path.join(self.home, ".claude", "skills", "mine")))
        self.assertTrue(os.path.islink(os.path.join(self.repo, ".artifacts")))
        self.assertTrue(os.path.islink(os.path.join(self.home, ".gemini", "config", "rules", "a.md")))
        with open(os.path.join(self.home, ".claude", "CLAUDE.md")) as f:
            self.assertEqual(f.readline().strip(), "@~/.agents/AGENTS.md")
        self.assertIn(os.path.join(self.home, ".claude", "skills", "up"), [a.dest for a in lk.actions if a.status == "missing"])
        again = self.apply()
        self.assertEqual({a.status for a in again.actions} - {"ok", "missing"}, set())

    def test_t3_antigravity_config_gets_rules_and_skills_but_keeps_its_own_skills_folder(self):
        t3 = os.path.join(self.home, ".t3", "userdata", "providers", "antigravity", "x", "config")
        os.makedirs(t3)
        self.apply()
        gemini = os.path.join(self.home, ".gemini", "config")
        self.assertEqual(os.path.realpath(os.path.join(t3, "skills")), os.path.realpath(os.path.join(gemini, "skills")))
        self.assertEqual(os.path.realpath(os.path.join(t3, "rules")), os.path.realpath(os.path.join(gemini, "rules")))
        os.unlink(os.path.join(t3, "skills"))
        os.makedirs(os.path.join(t3, "skills"))
        lk = self.apply()
        self.assertFalse(os.path.islink(os.path.join(t3, "skills")))
        self.assertNotIn(os.path.join(t3, "skills"), [a.dest for a in lk.actions])

    def test_real_file_is_never_overwritten(self):
        dest = os.path.join(self.home, ".codex", "AGENTS.md")
        touch(dest, "mine")
        lk = self.apply()
        self.assertIn(("skip", dest), [(a.status, a.dest) for a in lk.actions])
        with open(dest) as f:
            self.assertEqual(f.read(), "mine")

    def test_dry_run_writes_nothing(self):
        lk = self.apply(dry_run=True)
        self.assertGreater(len(lk.actions), 5)
        self.assertEqual(os.listdir(self.home), ["code"])
        self.assertEqual(os.listdir(self.repo), [".git"])

    def test_github_skill_with_vendored_path_is_linked_into_the_hub(self):
        touch(os.path.join(self.profile_dir, "skills", "up", "SKILL.md"))
        self.profile["skills"][1]["source"]["path"] = "skills/up"
        lk = self.apply()
        hub_link = os.path.join(self.home, ".agents", "skills", "up")
        self.assertEqual(os.path.realpath(hub_link), os.path.realpath(os.path.join(self.profile_dir, "skills", "up")))
        self.assertEqual([a for a in lk.actions if a.status == "missing"], [])

    def test_artifacts_exclude_skips_the_repo(self):
        self.profile["artifacts_exclude"] = ["demo"]
        self.apply()
        self.assertFalse(os.path.lexists(os.path.join(self.repo, ".artifacts")))

    def test_profile_rejects_unknown_key_and_bad_sha(self):
        self.profile["typo"] = 1
        with self.assertRaises(ProfileError):
            load(self.write_profile(), self.home)
        del self.profile["typo"]
        self.profile["skills"][1]["source"]["sha"] = "main"
        with self.assertRaises(ProfileError):
            load(self.write_profile(), self.home)

    def test_missing_notes_folder_is_created_and_check_warns_instead_of_crashing(self):
        import shutil

        from agent_harness import check

        shutil.rmtree(os.path.join(self.profile_dir, "projects"))
        results = check.run(self.write_profile(), self.home)
        self.assertEqual([r.status for r in results if r.name == "project notes folder exists"], ["WARN"])
        lk = self.apply()
        self.assertTrue(os.path.isdir(os.path.join(self.profile_dir, "projects")))
        self.assertFalse([a for a in lk.actions if a.dest.endswith(".agents/projects") and a.status == "missing"])

    def test_claude_session_hook_is_merged_once_without_touching_other_keys(self):
        settings = os.path.join(self.home, ".claude", "settings.json")
        touch(settings, json.dumps({"model": "x", "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "other"}]}]}}))
        self.apply()
        self.apply()
        with open(settings) as f:
            data = json.load(f)
        commands = [h["command"] for e in data["hooks"]["SessionStart"] for h in e["hooks"]]
        self.assertEqual(data["model"], "x")
        self.assertEqual(commands[0], "other")
        self.assertEqual(len([c for c in commands if "refresh --profile" in c]), 1)

    def test_claude_session_hook_is_created_and_left_alone_when_already_there(self):
        settings = os.path.join(self.home, ".claude", "settings.json")
        self.apply()
        with open(settings) as f:
            self.assertIn("refresh --profile", f.read())
        existing = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "$HOME/.agents/scripts/link-project-notes.sh"}]}]}}
        touch(settings, json.dumps(existing))
        self.apply()
        with open(settings) as f:
            self.assertEqual(json.load(f), existing)

    def test_claude_settings_that_are_not_json_are_not_touched(self):
        settings = os.path.join(self.home, ".claude", "settings.json")
        touch(settings, "{broken")
        lk = self.apply()
        with open(settings) as f:
            self.assertEqual(f.read(), "{broken")
        self.assertTrue(lk.failed)


if __name__ == "__main__":
    unittest.main()
