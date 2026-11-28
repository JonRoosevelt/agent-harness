import os
import re
import tempfile
import unittest

from agent_harness import answers as ans
from agent_harness import tui
from fixtures import run_setup_quiet, setup_args
from test_setup_ux import UxBase
from test_wizard import NO_BINARIES, load

ENTER, UP, DOWN, SPACE, CTRL_C, CTRL_U = "\r", "\x1b[A", "\x1b[B", " ", "\x03", "\x15"
SKIP = not tui.importable() and not os.environ.get("AGENT_HARNESS_REQUIRE_TUI")


class FakeStream:
    def __init__(self, tty):
        self.tty = tty

    def isatty(self):
        return self.tty


class BackendChoiceTest(unittest.TestCase):
    def wanted(self, plain=False, env=None, stdin=True, stdout=True, installed=True):
        env = {"TERM": "xterm-256color", **(env or {})}
        return tui.wanted(plain, env, FakeStream(stdin), FakeStream(stdout), lambda: installed)

    def test_uses_the_tui_on_a_capable_terminal_with_the_extra(self):
        self.assertTrue(self.wanted())

    def test_every_reason_to_stay_plain_wins(self):
        for kw in ({"plain": True}, {"installed": False}, {"stdin": False}, {"stdout": False},
                   {"env": {"NO_COLOR": "1"}}, {"env": {"TERM": "dumb"}}, {"env": {"TERM": ""}}):
            with self.subTest(kw):
                self.assertFalse(self.wanted(**kw))

    def test_an_empty_no_color_does_not_count(self):
        self.assertTrue(self.wanted(env={"NO_COLOR": ""}))


class KeyedTui(tui.Tui):
    """Feeds real key presses to each questionary prompt, chosen by regex on its message; unmatched prompts get Enter."""

    def __init__(self, pipe, steps):
        super().__init__()
        self.pipe, self.steps, self.seen = pipe, list(steps), []

    def _run(self, message, question):
        keys = ENTER
        for i, (rx, pressed) in enumerate(self.steps):
            if re.search(rx, message):
                keys = pressed
                del self.steps[i]
                break
        self.seen.append(message)
        self.pipe.send_text(keys)
        return super()._run(message, question)


@unittest.skipIf(SKIP, "questionary not installed (pip install 'agent-harness[tui]')")
class TuiWizardTest(UxBase):
    def drive(self, *steps, profile=None):
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        args = setup_args(profile or self.profile, no_apply=True)
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            self.keyed = KeyedTui(pipe, steps)
            return run_setup_quiet(args, self.home, fetcher=self.rules_fetcher(), which=NO_BINARIES, tui=self.keyed)

    def saved(self, profile=None):
        return load(os.path.join(profile or self.profile, "answers.json"))

    def test_enter_everywhere_gives_the_same_answers_as_the_line_prompts(self):
        code, out = self.drive()
        self.assertEqual(code, 0, out)
        plain = os.path.join(self.home, ".plain-profile")
        code, out = self.interactive_plain(plain)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved(), self.saved(plain))
        self.assertIn("[3/11] voice", out)

    def interactive_plain(self, profile):
        from fixtures import Script

        return run_setup_quiet(setup_args(profile, no_apply=True), self.home, input_fn=Script(), fetcher=self.rules_fetcher(), which=NO_BINARIES)

    def test_arrow_keys_move_the_highlight_in_a_select(self):
        code, out = self.drive(("How should replies sound", DOWN + DOWN + ENTER))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved()["voice"]["style"], "caveman-full")

    def test_space_toggles_an_item_in_a_checkbox_list(self):
        self.drive()
        baseline = self.saved()["harnesses"]
        first = list(ans.HARNESS_IDS)[0]
        other = os.path.join(self.home, ".toggled")
        code, out = self.drive(("Which harnesses", SPACE + ENTER), profile=other)
        self.assertEqual(code, 0, out)
        self.assertNotEqual(first in self.saved(other)["harnesses"], first in baseline)

    def test_yes_no_defaults_and_arrow_override(self):
        code, out = self.drive(("Allow headings", UP + ENTER))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved()["voice"]["headings"], "allow")

    def test_text_field_is_prefilled_and_editable(self):
        code, out = self.drive(("Which language should replies", DOWN + ENTER), (r"Which language\?", CTRL_U + "Spanish" + ENTER))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved()["language"]["reply_language"], "Spanish")

    def test_back_choice_in_a_select_redoes_the_previous_section(self):
        code, out = self.drive(("How should replies sound", UP + ENTER))
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("[2/11] language"), 2)
        self.assertEqual(out.count("[3/11] voice"), 2)

    def test_typing_back_in_a_text_field_restarts_the_section(self):
        code, out = self.drive(("Which language should replies", DOWN + ENTER), (r"Which language\?", CTRL_U + "back" + ENTER))
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("[2/11] language"), 2)
        self.assertEqual(self.saved()["language"]["reply_language"], "English")

    def test_ctrl_c_asks_before_quitting_and_no_keeps_going(self):
        code, out = self.drive(("How should replies sound", CTRL_C), ("Quit setup", "n"))
        self.assertEqual(code, 0, out)
        self.assertEqual(sum("How should replies sound" in m for m in self.keyed.seen), 2)

    def test_ctrl_c_then_yes_quits_with_the_draft_saved(self):
        code, out = self.drive(("How should replies sound", CTRL_C), ("Quit setup", "y"))
        self.assertEqual(code, 130, out)
        self.assertTrue(os.path.exists(self.draft))
        self.assertFalse(os.path.exists(os.path.join(self.profile, "profile.json")))

    def test_summary_menu_edits_one_section_then_writes(self):
        code, out = self.drive(
            ("Write the profile", DOWN + ENTER),
            ("Edit which section", DOWN + DOWN + ENTER),
            ("How should replies sound", ENTER),
            ("How should replies sound", DOWN + ENTER),
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("Summary:"), 2)
        self.assertEqual(self.saved()["voice"]["style"], "caveman-lite")

    def test_summary_menu_quit_writes_nothing(self):
        code, out = self.drive(("Write the profile", DOWN + DOWN + ENTER))
        self.assertEqual(code, 130, out)
        self.assertFalse(os.path.exists(os.path.join(self.profile, "profile.json")))

    def test_resume_from_a_draft_through_the_tui(self):
        self.drive(("How should replies sound", CTRL_C), ("Quit setup", "y"))
        code, out = self.drive(("Found an unfinished setup", ENTER))
        self.assertEqual(code, 0, out)
        self.assertTrue(any("Found an unfinished setup" in m for m in self.keyed.seen))
        self.assertNotIn("[1/11] harnesses", out)
        self.assertIn("[3/11] voice", out)
        self.assertFalse(os.path.exists(self.draft))

    def test_path_fields_complete_the_last_comma_separated_entry(self):
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "checkouts"))
            done = [c.text for c in tui.Tui().completer.get_completions(Document(f"~/elsewhere, {root}/chec"), CompleteEvent())]
        self.assertEqual(done, ["kouts"])

    def test_session_log_records_tui_answers(self):
        self.drive(("How should replies sound", DOWN + ENTER))
        logs = os.listdir(os.path.join(self.home, ".agent-harness"))
        with open(os.path.join(self.home, ".agent-harness", logs[0])) as f:
            self.assertIn("> caveman-lite", f.read())


if __name__ == "__main__":
    unittest.main()
