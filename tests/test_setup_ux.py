import glob
import json
import os
import tempfile
import unittest
from unittest import mock

from agent_harness import answers as ans
from agent_harness import prompt as prompt_mod
from agent_harness import template
from agent_harness.setup import load_answers
from fixtures import FakeFetcher, Script, make_tree, run_setup_quiet, setup_args, write, write_json
from test_wizard import NO_BINARIES, WizardBase, load, text


class UxBase(WizardBase):
    def interactive(self, script, fetcher=None, **kw):
        kw.setdefault("which", NO_BINARIES)
        args = setup_args(self.profile, no_apply=True, **{k: kw.pop(k) for k in ("edit",) if k in kw})
        return run_setup_quiet(args, self.home, input_fn=script, fetcher=fetcher or FakeFetcher(), **kw)

    def rules_fetcher(self):
        root = tempfile.mkdtemp(dir=self.tmp.name)
        return FakeFetcher({
            "JuliusBrussee/caveman": (make_tree(os.path.join(root, "c"), {".cursor/rules/caveman.mdc": "c", "LICENSE": "MIT"}), "a" * 40),
            "DietrichGebert/ponytail": (make_tree(os.path.join(root, "p"), {".cursor/rules/ponytail.mdc": "p", "LICENSE": "MIT"}), "b" * 40),
        })

    @property
    def draft(self):
        return self.profile + ".setup-draft.json"


class NavigationTest(UxBase):
    def test_progress_labels_and_summary_come_before_anything_is_written(self):
        code, out = self.interactive(Script())
        self.assertEqual(code, 0, out)
        for label in ("[1/11] harnesses", "[3/11] voice", "[11/11] backup"):
            self.assertIn(label, out)
        self.assertLess(out.index("Summary:"), out.index("Wrote "))
        self.assertIn("voice         plain", out)

    def test_back_at_the_first_prompt_redoes_the_previous_section(self):
        script = Script((r"How should replies sound", "back"), (r"Which language should replies use", "2"), (r"Which language\?", "Spanish"))
        code, out = self.interactive(script)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("[2/11] language"), 2)
        self.assertEqual(out.count("[3/11] voice"), 2)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["language"]["reply_language"], "Spanish")

    def test_back_in_the_middle_of_a_section_restarts_that_section(self):
        script = Script((r"How should replies sound", "3"), (r"Allow headings", "<"), (r"How should replies sound", "2"))
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("[3/11] voice"), 2)
        self.assertEqual(out.count("[2/11] language"), 1)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["voice"]["style"], "caveman-lite")

    def test_back_on_the_first_section_has_nowhere_to_go(self):
        code, out = self.interactive(Script((r"Which harnesses", "back")))
        self.assertEqual(code, 0, out)
        self.assertIn("nothing earlier", out)

    def test_summary_edit_reasks_one_section_then_writes(self):
        script = Script(
            (r"How should replies sound", "3"),
            (r"Simplest-solution", "y"),
            (r"Write the profile", "edit voice"),
            (r"How should replies sound", "1"),
        )
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("Summary:"), 2)
        saved = load(os.path.join(self.profile, "answers.json"))
        self.assertEqual(saved["voice"]["style"], "plain")
        self.assertEqual(load(os.path.join(self.profile, "profile.json"))["rules"]["files"], ["rules/ponytail.mdc"])

    def test_summary_no_writes_nothing_and_keeps_the_draft(self):
        code, out = self.interactive(Script((r"Write the profile", "n")))
        self.assertEqual(code, 130)
        self.assertFalse(os.path.exists(self.profile))
        self.assertTrue(os.path.isfile(self.draft))

    def test_unknown_summary_answer_is_explained(self):
        code, out = self.interactive(Script((r"Write the profile", "edit nothing")))
        self.assertEqual(code, 0, out)
        self.assertIn("answer y, n, or edit <section>", out)


class InterruptTest(UxBase):
    def test_first_ctrl_c_asks_and_no_continues_the_same_question(self):
        script = Script((r"Simplest-solution", KeyboardInterrupt), (r"Quit setup", "n"), (r"Simplest-solution", "y"))
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(sum("Quit setup" in line for line in script.transcript), 1)
        self.assertEqual(sum("Simplest-solution" in line for line in script.transcript), 2)
        self.assertTrue(load(os.path.join(self.profile, "answers.json"))["engineering"]["simplest"])

    def test_ctrl_c_then_yes_quits_with_answers_saved_and_nothing_written(self):
        script = Script((r"How should replies sound", "3"), (r"Simplest-solution", KeyboardInterrupt), (r"Quit setup", "y"))
        code, out = self.interactive(script)
        self.assertEqual(code, 130)
        self.assertIn("Your answers so far are saved", "\n".join(script.transcript))
        self.assertIn("run setup again to resume", out)
        self.assertFalse(os.path.exists(self.profile))
        saved = load(self.draft)
        self.assertEqual(saved["answers"]["voice"]["style"], "caveman-full")
        self.assertEqual(os.stat(self.draft).st_mode & 0o777, 0o600)

    def test_eof_is_treated_like_ctrl_c(self):
        script = Script((r"Simplest-solution", EOFError), (r"Quit setup", EOFError))
        code, out = self.interactive(script)
        self.assertEqual(code, 130)
        self.assertFalse(os.path.exists(self.profile))

    def test_eof_then_no_keeps_asking(self):
        script = Script((r"Simplest-solution", EOFError), (r"Quit setup", "n"), (r"Simplest-solution", "y"))
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)

    def stop_in_engineering(self):
        script = Script((r"How should replies sound", "3"), (r"Simplest-solution", KeyboardInterrupt), (r"Quit setup", "y"))
        self.assertEqual(self.interactive(script)[0], 130)

    def test_resume_skips_answered_sections_and_removes_the_draft(self):
        self.stop_in_engineering()
        script = Script((r"unfinished setup", "1"))
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        for done in ("harnesses", "language", "voice"):
            self.assertNotIn(f"] {done}", out)
        self.assertIn("] engineering", out)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["voice"]["style"], "caveman-full")
        self.assertFalse(os.path.exists(self.draft))

    def test_start_over_ignores_the_draft(self):
        self.stop_in_engineering()
        script = Script((r"unfinished setup", "2"))
        code, out = self.interactive(script)
        self.assertEqual(code, 0, out)
        self.assertIn("] harnesses", out)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["voice"]["style"], "plain")

    def test_discard_deletes_the_draft_and_quits(self):
        self.stop_in_engineering()
        code, out = self.interactive(Script((r"unfinished setup", "3")))
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.draft))
        self.assertFalse(os.path.exists(self.profile))

    def test_a_corrupt_draft_is_ignored(self):
        write(self.draft, "{not json")
        code, out = self.interactive(Script())
        self.assertEqual(code, 0, out)
        self.assertNotIn("unfinished", out)

    def test_back_after_resume_still_reaches_earlier_sections(self):
        self.stop_in_engineering()
        script = Script((r"unfinished setup", "1"), (r"Simplest-solution", "back"))
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("] voice"), 1)
        self.assertEqual(out.count("] engineering"), 2)


class RulesSuggestionTest(UxBase):
    def test_plain_voice_suggests_no_caveman(self):
        code, out = self.interactive(Script())
        self.assertEqual(code, 0, out)
        self.assertIn("Current rules: none", out)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["rules"]["entries"], [])

    def test_ponytail_only_when_simplest_mode_is_on(self):
        code, out = self.interactive(Script((r"Simplest-solution", "y")), fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertIn("Current rules: ponytail\n", out)
        self.assertNotIn("caveman", out.split("Current rules:")[1].split("\n")[0])

    def test_only_caveman_voices_derive_caveman(self):
        for style in ans.VOICE_STYLES:
            a = ans.defaults(self.home, NO_BINARIES, detected=[])
            a["voice"]["style"] = style
            self.assertEqual(ans.derived_rules(a), ["caveman"] if style.startswith("caveman") else [], style)

    def test_switching_voice_from_the_summary_refreshes_the_untouched_suggestion(self):
        script = Script((r"How should replies sound", "3"), (r"Write the profile", "edit voice"), (r"How should replies sound", "1"))
        code, out = self.interactive(script)
        self.assertEqual(code, 0, out)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["rules"]["entries"], [])

    def test_a_rule_the_user_added_survives_a_voice_change(self):
        mine = os.path.join(self.tmp.name, "mine.mdc")
        write(mine, "mine")
        script = Script((r"How should replies sound", "3"), (r"Add a rule", mine), (r"Write the profile", "edit voice"), (r"How should replies sound", "1"))
        code, out = self.interactive(script, fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(load(os.path.join(self.profile, "profile.json"))["rules"]["files"], ["rules/caveman.mdc", "rules/mine.mdc"])


class CodeRootsTest(UxBase):
    def roots_questions(self, script):
        return sum("Folders holding your git checkouts" in line for line in script.transcript)

    def test_full_run_asks_for_code_roots_once_and_reuses_the_answer(self):
        script = Script((r"Folders holding your git checkouts", "~/code"))
        code, out = self.interactive(script)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.roots_questions(script), 1)
        self.assertEqual(load(os.path.join(self.profile, "profile.json"))["code_roots"], ["~/code"])

    def test_editing_projects_alone_still_asks_for_them(self):
        self.interactive(Script())
        script = Script((r"Folders holding your git checkouts", "~/code"))
        code, out = self.interactive(script, edit="projects")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.roots_questions(script), 1)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["projects"]["code_roots"], ["~/code"])

    def test_redoing_skills_does_not_duplicate_entries(self):
        script = Script((r"Folders holding your git checkouts", os.path.join(self.home, "code")), (r"Write the profile", "edit skills"))
        write(os.path.join(self.home, ".claude", "skills", "alpha", "SKILL.md"), "mine")
        code, out = self.interactive(script)
        self.assertEqual(code, 0, out)
        self.assertNotIn("listed twice", out)
        self.assertEqual([s["name"] for s in load(os.path.join(self.profile, "profile.json"))["skills"]].count("alpha"), 1)


class SessionLogTest(UxBase):
    def test_log_records_prompts_and_answers_and_its_path_is_printed_twice(self):
        code, out = self.interactive(Script((r"How should replies sound", "3")), fetcher=self.rules_fetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("Session log: ~/.agent-harness/setup-"), 2)
        [log] = glob.glob(os.path.join(self.home, ".agent-harness", "setup-*.log"))
        body = text(log)
        self.assertIn("? Choose 1-5", body)
        self.assertIn("> 3", body)
        self.assertIn("How should replies sound?", body)
        self.assertEqual(os.stat(log).st_mode & 0o777, 0o600)

    def test_non_interactive_runs_write_no_log(self):
        self.setup()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".agent-harness")))


class TemplateTest(UxBase):
    def make(self, **kw):
        path = os.path.join(self.tmp.name, "answers.jsonc")
        code, out = run_setup_quiet(setup_args(self.profile, answers_template=path, **kw), self.home, which=NO_BINARIES)
        return path, code, out

    def test_every_answer_field_has_a_comment(self):
        for key, value in ans.defaults(self.home, NO_BINARIES, detected=[]).items():
            if isinstance(value, dict) and key != "profile_extra":
                for field in value:
                    self.assertIn(f"{key}.{field}", template.COMMENTS)
            else:
                self.assertIn(key, template.COMMENTS)

    def test_template_round_trips_through_setup_answers(self):
        write_json(os.path.join(self.home, ".claude", "settings.json"), {"enabledPlugins": {"p@m": True}, "extraKnownMarketplaces": {"m": {"source": {"repo": "o/m"}}}})
        path, code, out = self.make()
        self.assertEqual(code, 0, out)
        self.assertIn(f"setup --answers {path}", out)
        self.assertIn("// Harnesses to wire", text(path))
        loaded = ans.resolve(self.home, load_answers(path), NO_BINARIES)
        self.assertEqual(loaded, template.detected_defaults(self.home, NO_BINARIES))
        self.assertEqual(loaded["projects"]["code_roots"], ["~/code"])
        self.assertEqual(loaded["plugins"]["entries"], [{"name": "p@m", "enabled": True}])
        code, out = self.setup(answers=path)
        self.assertEqual(code, 0, out)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["plugins"]["entries"], [{"name": "p@m", "enabled": True}])

    def test_edited_template_values_win(self):
        path, _, _ = self.make()
        edited = text(path).replace('"style": "plain"', '"style": "caveman-lite"')
        write(path, edited)
        code, out = self.setup(answers=path)
        self.assertEqual(code, 0, out)
        self.assertEqual(load(os.path.join(self.profile, "answers.json"))["voice"]["style"], "caveman-lite")

    def test_existing_file_is_kept_without_force(self):
        path, _, _ = self.make()
        write(path, "mine")
        _, code, out = self.make()
        self.assertEqual(code, 2)
        self.assertEqual(text(path), "mine")
        self.assertIn("--force", out)
        _, code, _ = self.make(force=True)
        self.assertEqual(code, 0)

    def test_comment_stripper_leaves_slashes_inside_strings(self):
        raw = '{"a": "https://x.y/z", // note\n "b": "q\\"//r"}'
        self.assertEqual(json.loads(template.strip_comments(raw)), {"a": "https://x.y/z", "b": 'q"//r'})

    def test_template_does_not_touch_the_profile_or_ask_anything(self):
        _, code, _ = self.make()
        self.assertFalse(os.path.exists(self.profile))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".agent-harness")))


class LineEditingTest(unittest.TestCase):
    def test_path_completer_lists_matches_and_marks_folders(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "code", "demo"))
            write(os.path.join(home, "code.txt"), "")
            complete = prompt_mod.path_completer(home)
            matches = [m for m in iter(lambda c=iter(range(10)): complete("~/co", next(c, 99)), None)]
            self.assertEqual(matches, ["~/code/", "~/code.txt"])
            self.assertEqual(complete("~", 0), "~/")
            self.assertEqual(complete(os.path.join(home, "code/d"), 0), os.path.join(home, "code", "demo") + "/")
            self.assertIsNone(complete("~/zzz", 0))

    def test_prompts_work_without_readline(self):
        with mock.patch.object(prompt_mod, "readline", None):
            p = prompt_mod.Prompt(True, lambda _q: "x", out=lambda *_a, **_k: None)
            self.assertEqual(p.text("q", path=True), "x")


if __name__ == "__main__":
    unittest.main()
