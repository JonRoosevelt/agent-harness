import json
import os
import tempfile
import unittest

from agent_harness import render
from fixtures import FakeFetcher, Script, make_home, make_tree, run_setup_quiet, setup_args, write, write_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE_ANSWERS = os.path.join(ROOT, "examples", "answers.json")
NO_BINARIES = lambda _name: None


def load(path):
    with open(path) as f:
        return json.load(f)


def text(path):
    with open(path) as f:
        return f.read()


class WizardBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = make_home(self.tmp.name)
        self.profile = os.path.join(self.home, ".agent-profile")
        self.answers = EXAMPLE_ANSWERS

    def setup(self, **kw):
        kw.setdefault("answers", self.answers)
        kw.setdefault("which", NO_BINARIES)
        profile = kw.pop("profile", self.profile)
        flags = {k: kw.pop(k) for k in ("answers", "edit", "import_source", "force", "no_apply") if k in kw}
        flags.setdefault("no_apply", True)
        return run_setup_quiet(setup_args(profile, **flags), self.home, **kw)

    def agents(self):
        return text(os.path.join(self.profile, "AGENTS.md"))


class NonInteractiveTest(WizardBase):
    def test_example_answers_write_profile_apply_and_check_clean(self):
        code, out = self.setup(no_apply=False)
        self.assertEqual(code, 0, out)
        profile = load(os.path.join(self.profile, "profile.json"))
        self.assertEqual(profile["harnesses"], ["claude", "cursor", "codex", "antigravity"])
        self.assertEqual([s["name"] for s in profile["skills"]], ["harness-check", "harness-migrate"])
        self.assertEqual(profile["cursor_user_rules"], "cursor/user-rules.txt")
        self.assertTrue(os.path.isfile(os.path.join(self.profile, "cursor", "user-rules.txt")))
        self.assertTrue(os.path.islink(os.path.join(self.home, ".claude", "skills", "harness-check")))
        self.assertIn("All checks passed.", out)
        self.assertIn("User Rules", out)

    def test_generated_agents_md_has_marked_blocks_for_every_answer(self):
        self.setup()
        agents = self.agents()
        for name in ("language", "voice", "harnesses", "rules", "engineering", "projects"):
            self.assertIn(render.begin(name), agents)
            self.assertIn(render.end(name), agents)
        self.assertNotIn(render.begin("bot"), agents)
        self.assertIn("`ship-loop`", agents)
        self.assertTrue(agents.startswith("---\n"))

    def test_saved_answers_roundtrip_to_the_same_profile(self):
        self.setup()
        first = text(os.path.join(self.profile, "profile.json"))
        again = os.path.join(self.tmp.name, "again")
        self.setup(profile=again, answers=os.path.join(self.profile, "answers.json"))
        self.assertEqual(text(os.path.join(again, "profile.json")), first)

    def test_refuses_a_non_empty_profile_without_force(self):
        write(os.path.join(self.profile, "keep.txt"), "mine")
        code, out = self.setup()
        self.assertEqual(code, 2)
        self.assertIn("not empty", out)
        self.assertEqual(os.listdir(self.profile), ["keep.txt"])

    def test_force_keeps_a_handwritten_agents_md_and_says_so(self):
        write(os.path.join(self.profile, "AGENTS.md"), "my own words\n")
        code, out = self.setup(force=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.agents(), "my own words\n")
        self.assertIn("no agent-harness markers", out)
        self.assertTrue(os.path.isfile(os.path.join(self.profile, "profile.json")))

    def test_unknown_answer_key_is_rejected_and_nothing_is_written(self):
        bad = write_json(os.path.join(self.tmp.name, "bad.json"), {"voice": {"stlye": "plain"}})
        code, out = self.setup(answers=bad)
        self.assertEqual(code, 2)
        self.assertIn("unknown keys", out)
        self.assertFalse(os.path.exists(self.profile))

    def test_failed_generation_leaves_no_half_written_profile(self):
        bad = write_json(os.path.join(self.tmp.name, "bad.json"), {"skills": {"entries": ["nobody/nothing"], "bundled": []}})
        code, out = self.setup(answers=bad, fetcher=FakeFetcher())
        self.assertEqual(code, 2)
        self.assertIn("cannot fetch", out)
        self.assertFalse(os.path.exists(self.profile))

    def test_bot_answers_add_a_block_and_the_backup_entry(self):
        data = load(EXAMPLE_ANSWERS)
        data["bot"] = {"enabled": True, "dir": "~/bot", "name": "helper", "exceptions": ["draft_prs"]}
        self.setup(answers=write_json(os.path.join(self.tmp.name, "bot.json"), data))
        self.assertIn("Pull requests open as drafts.", self.agents())
        self.assertNotIn("Never post", self.agents())
        profile = load(os.path.join(self.profile, "profile.json"))
        self.assertEqual(profile["bot"], {"dir": "~/bot"})
        self.assertEqual(profile["backup"]["extra"][0]["path"], "~/bot")

    def test_instructions_file_is_copied_and_never_marked(self):
        mine = os.path.join(self.tmp.name, "mine.md")
        write(mine, "hand written\n")
        data = {**load(EXAMPLE_ANSWERS), "instructions_file": mine}
        code, out = self.setup(answers=write_json(os.path.join(self.tmp.name, "i.json"), data))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.agents(), "hand written\n")


class EditTest(WizardBase):
    def edit(self, section, answers):
        path = write_json(os.path.join(self.tmp.name, f"{section}.json"), answers)
        return self.setup(edit=section, answers=path)

    def test_edit_rerenders_only_its_block_and_keeps_free_text(self):
        self.setup()
        agents = self.agents()
        free = "## My notes\nKeep this line.\n"
        write(os.path.join(self.profile, "AGENTS.md"), agents.replace(render.FOOTER, free + render.FOOTER))
        before = self.agents()
        code, out = self.edit("voice", {"voice": {"style": "custom", "custom": "Talk like a pirate."}})
        self.assertEqual(code, 0, out)
        after = self.agents()
        self.assertIn("Talk like a pirate.", after)
        self.assertIn(free, after)
        self.assertEqual(self.block(before, "language"), self.block(after, "language"))
        self.assertEqual(self.block(before, "engineering"), self.block(after, "engineering"))
        self.assertNotEqual(self.block(before, "voice"), self.block(after, "voice"))
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["voice"]["style"], "custom")
        self.assertIn("Follow the voice section", text(os.path.join(self.profile, "cursor", "user-rules.txt")))

    def block(self, doc, name):
        start, stop = doc.index(render.begin(name)), doc.index(render.end(name))
        return doc[start:stop]

    def test_edit_leaves_a_handwritten_agents_md_untouched(self):
        mine = os.path.join(self.tmp.name, "mine.md")
        write(mine, "hand written\n")
        data = {**load(EXAMPLE_ANSWERS), "instructions_file": mine}
        self.setup(answers=write_json(os.path.join(self.tmp.name, "i.json"), data))
        code, out = self.edit("engineering", {"engineering": {"simplest": True}})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.agents(), "hand written\n")
        self.assertIn("left untouched", out)
        self.assertTrue(load(os.path.join(self.profile, "answers.json"))["engineering"]["simplest"])

    def test_edit_keeps_an_edited_user_rules_file(self):
        self.setup()
        path = os.path.join(self.profile, "cursor", "user-rules.txt")
        write(path, "my own text\n")
        code, out = self.edit("language", {"language": {"reply": "fixed", "reply_language": "Spanish"}})
        self.assertEqual(code, 0, out)
        self.assertEqual(text(path), "my own text\n")
        self.assertIn("edited by hand", out)

    def test_edit_without_saved_answers_explains_itself(self):
        write(os.path.join(self.profile, "profile.json"), "{}")
        code, out = self.edit("voice", {})
        self.assertEqual(code, 2)
        self.assertIn("not made by setup", out)

    def test_edit_keeps_hand_written_profile_keys(self):
        self.setup()
        file = os.path.join(self.profile, "profile.json")
        data = load(file)
        data["links"] = [{"src": "a", "dest": "~/b"}]
        data["cursor_hooks"]["extra"] = [{"event": "stop", "command": "tool stop"}]
        write_json(file, data)
        self.edit("integrations", {"integrations": {"rtk": False}})
        kept = load(file)
        self.assertEqual(kept["links"], data["links"])
        self.assertEqual(kept["cursor_hooks"]["extra"], data["cursor_hooks"]["extra"])


class MarkerTest(unittest.TestCase):
    def test_block_replace_add_and_handwritten(self):
        doc = render.FRONTMATTER + "\n" + render.wrap("voice", "## Voice\nold") + "\n\nfree\n"
        replaced, status = render.replace_block(doc, "voice", "## Voice\nnew")
        self.assertEqual(status, "replaced")
        self.assertIn("new", replaced)
        self.assertTrue(replaced.endswith("\n\nfree\n"))
        added, status = render.replace_block(doc, "bot", "## Bot\nx")
        self.assertEqual(status, "added")
        self.assertIn(render.begin("bot"), added)
        self.assertEqual(render.replace_block("no markers here", "voice", "x"), ("no markers here", "untouched"))
        removed, _ = render.replace_block(replaced, "voice", "")
        self.assertNotIn("Voice", removed)
        self.assertIn("free", removed)


class InteractiveTest(WizardBase):
    def interactive(self, script, **kw):
        kw.setdefault("which", NO_BINARIES)
        return run_setup_quiet(setup_args(self.profile, no_apply=True), self.home, input_fn=script, **kw)

    def test_enter_accepts_every_recommended_default(self):
        script = Script((r"Choose numbers.*\[", "1"))
        code, out = self.interactive(script, fetcher=FakeFetcher())
        self.assertEqual(code, 0, out)
        saved = load(os.path.join(self.profile, "answers.json"))
        self.assertEqual(saved["voice"]["style"], "plain")
        self.assertEqual(saved["engineering"]["commit_policy"], "ask")
        self.assertEqual(saved["harnesses"], ["claude"])
        self.assertFalse(saved["bot"]["enabled"])
        self.assertIn("recommended", "\n".join(script.transcript) + out)

    def test_answers_land_in_the_profile(self):
        script = Script(
            (r"Choose numbers.*\[", "1,2"),
            (r"Which language should replies use", "2"),
            (r"Which language\?", "Spanish"),
            (r"How should replies sound", "3"),
            (r"Simplest-solution", "y"),
            (r"Commit and push policy", "2"),
            (r"Workflow names", "ship-loop, deploy"),
            (r"Do you run a bot", "y"),
            (r"Path to the bot", "~/mybot"),
            (r"What do you call the bot", "helper"),
        )
        rules = tempfile.mkdtemp(dir=self.tmp.name)
        fetcher = FakeFetcher({
            "JuliusBrussee/caveman": (make_tree(os.path.join(rules, "c"), {".cursor/rules/caveman.mdc": "caveman rule", "LICENSE": "MIT"}), "a" * 40),
            "DietrichGebert/ponytail": (make_tree(os.path.join(rules, "p"), {".cursor/rules/ponytail.mdc": "ponytail rule", "LICENSE": "MIT"}), "b" * 40),
        })
        code, out = self.interactive(script, fetcher=fetcher)
        self.assertEqual(code, 0, out)
        agents = self.agents()
        self.assertIn("Always reply in Spanish", agents)
        self.assertIn("caveman full", agents)
        self.assertIn("`ship-loop`, `deploy`", agents)
        self.assertIn("## Helper", agents)
        profile = load(os.path.join(self.profile, "profile.json"))
        self.assertEqual(profile["rules"]["files"], ["rules/caveman.mdc", "rules/ponytail.mdc"])
        self.assertEqual(profile["bot"], {"dir": "~/mybot"})

    def test_second_run_is_refused_and_edit_reasks_one_section(self):
        self.interactive(Script(), fetcher=FakeFetcher())
        code, out = self.interactive(Script(), fetcher=FakeFetcher())
        self.assertEqual(code, 2)
        script = Script((r"How should replies sound", "2"))
        code, out = run_setup_quiet(setup_args(self.profile, edit="voice", no_apply=True), self.home, input_fn=script, which=NO_BINARIES)
        self.assertEqual(code, 0, out)
        self.assertIn("caveman lite", self.agents())
        self.assertFalse(any("Which harnesses" in line for line in script.transcript))

    def test_import_a_folder_instead_of_answering(self):
        source = os.path.join(self.tmp.name, "other-profile")
        self.setup(profile=source)
        script = Script((r"Start from", "2"), (r"Where is it", source))
        code, out = self.interactive(script)
        self.assertEqual(code, 0, out)
        self.assertEqual(text(os.path.join(self.profile, "profile.json")), text(os.path.join(source, "profile.json")))
        self.assertIn("Manual steps left", out)


class ImportTest(WizardBase):
    def test_import_flag_with_a_folder_applies_and_checks(self):
        source = os.path.join(self.tmp.name, "src")
        self.setup(profile=source)
        code, out = self.setup(answers=None, import_source=source, no_apply=False)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.islink(os.path.join(self.home, ".agents", "AGENTS.md")))
        self.assertIn("All checks passed.", out)

    def test_import_refuses_a_non_empty_target(self):
        source = os.path.join(self.tmp.name, "src")
        self.setup(profile=source)
        write(os.path.join(self.profile, "x"), "1")
        code, out = self.setup(answers=None, import_source=source)
        self.assertEqual(code, 2)
        self.assertIn("not empty", out)


if __name__ == "__main__":
    unittest.main()
