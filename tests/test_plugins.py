import contextlib
import io
import json
import os
import unittest
from unittest import mock

from agent_harness import cli, finish, hooks, plugins
from agent_harness.profile import ProfileError, load
from fixtures import SandboxTest, Script, run_setup_quiet, setup_args, write, write_json

FAKE_CLAUDE = """#!/bin/sh
case "$*" in
  "plugin list --json") cat "$FAKE_CLAUDE_DIR/plugins.json" ;;
  "plugin marketplace list --json") cat "$FAKE_CLAUDE_DIR/markets.json" ;;
  *) echo "$*" >> "$FAKE_CLAUDE_DIR/calls"; [ -z "$FAKE_CLAUDE_FAIL" ] || { echo "boom" >&2; exit 1; } ;;
esac
"""
CLAUDE_BLOCK = {"plugins": {
    "marketplaces": [{"name": "tools", "source": "owner/tools"}, {"name": "extras", "source": "https://example.invalid/e.git"}],
    "plugins": [
        {"name": "a@tools", "enabled": True},
        {"name": "b@tools", "enabled": True},
        {"name": "c@extras", "enabled": True},
        {"name": "d@tools", "enabled": False},
    ],
}}


def read_json(path):
    with open(path) as f:
        return json.load(f)


def read_text(path):
    with open(path) as f:
        return f.read()


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*args)
    return code, out.getvalue()


class PluginBase(SandboxTest):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.home, "fakebin")
        self.state = os.path.join(self.home, "fakestate")
        write(os.path.join(self.bin, "claude"), FAKE_CLAUDE)
        os.chmod(os.path.join(self.bin, "claude"), 0o755)
        self.installed([])
        self.markets([])
        env = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_CLAUDE_DIR": self.state}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.with_plugins()

    def installed(self, rows):
        write(os.path.join(self.state, "plugins.json"), json.dumps([{"id": i, "enabled": on} for i, on in rows]))

    def markets(self, names):
        write(os.path.join(self.state, "markets.json"), json.dumps([{"name": n} for n in names]))

    def with_plugins(self, block=CLAUDE_BLOCK):
        raw = read_json(self.profile_file)
        raw["claude"] = block
        write_json(self.profile_file, raw)

    def calls(self):
        path = os.path.join(self.state, "calls")
        return read_text(path).splitlines() if os.path.exists(path) else []


class PlanTest(PluginBase):
    def plan(self, **kw):
        return plugins.plan(load(self.profile_file, self.home).claude_plugins, **kw)

    def test_missing_marketplaces_and_plugins_become_exact_cli_lines(self):
        self.installed([("a@tools", True)])
        self.markets(["tools"])
        self.assertEqual(plugins.lines(self.plan()), [
            "claude plugin marketplace add https://example.invalid/e.git",
            "claude plugin install b@tools",
            "claude plugin install c@extras",
        ])

    def test_installed_but_disabled_is_enabled_not_reinstalled_and_disabled_in_profile_is_ignored(self):
        self.installed([("a@tools", False), ("b@tools", True), ("c@extras", True), ("d@tools", False)])
        self.markets(["tools", "extras"])
        self.assertEqual(plugins.lines(self.plan()), ["claude plugin enable a@tools"])

    def test_everything_present_is_an_empty_plan(self):
        self.installed([("a@tools", True), ("b@tools", True), ("c@extras", True)])
        self.markets(["tools", "extras"])
        self.assertTrue(self.plan().empty)

    def test_no_cli_lists_everything_enabled(self):
        pl = self.plan(which=lambda _name: None)
        self.assertFalse(pl.cli)
        self.assertEqual(len(plugins.lines(pl)), 5)

    def test_unreadable_cli_output_counts_as_nothing_installed(self):
        write(os.path.join(self.state, "plugins.json"), "not json")
        pl = self.plan()
        self.assertFalse(pl.cli)
        self.assertIn("claude plugin install a@tools", plugins.lines(pl))

    def test_marketplace_missing_from_the_profile_is_reported_not_guessed(self):
        self.with_plugins({"plugins": {"plugins": [{"name": "z@ghost"}]}})
        pl = self.plan()
        self.assertEqual(pl.unknown, ["ghost"])
        self.assertEqual(plugins.lines(pl), ["claude plugin install z@ghost"])
        self.assertIn("marketplace ghost is not in profile.json", "\n".join(finish.plugin_steps(pl)))

    def test_source_with_shell_characters_is_quoted(self):
        pl = plugins.Plan(cli=True, add=[("m", "a b;rm")])
        self.assertEqual(plugins.lines(pl), ["claude plugin marketplace add 'a b;rm'"])


class SettingsTest(SandboxTest):
    def test_reads_only_the_two_plugin_keys(self):
        write(os.path.join(self.home, ".claude", "settings.json"), json.dumps({
            "env": {"ANTHROPIC_AUTH_TOKEN": "SECRET-VALUE"},
            "enabledPlugins": {"x@m1": True, "y@m1": False, "bad": True},
            "extraKnownMarketplaces": {
                "m1": {"source": {"source": "github", "repo": "o/r"}},
                "m2": {"source": {"source": "git", "url": "https://example.invalid/m2.git"}},
                "m3": {"source": {"source": "settings"}},
            },
        }))
        markets, entries = plugins.from_settings(self.home)
        self.assertEqual(markets, [{"name": "m1", "source": "o/r"}, {"name": "m2", "source": "https://example.invalid/m2.git"}])
        self.assertEqual(entries, [{"name": "x@m1", "enabled": True}, {"name": "y@m1", "enabled": False}])
        self.assertNotIn("SECRET", json.dumps([markets, entries]))

    def test_missing_or_broken_settings_give_nothing(self):
        self.assertEqual(plugins.from_settings(self.home), ([], []))
        write(os.path.join(self.home, ".claude", "settings.json"), "{")
        self.assertEqual(plugins.from_settings(self.home), ([], []))


class ProfileTest(PluginBase):
    def test_bad_entries_are_refused(self):
        for block in (
            {"plugins": {"plugins": [{"name": "nomarket"}]}},
            {"plugins": {"plugins": [{"name": "-x@m"}]}},
            {"plugins": {"marketplaces": [{"name": "m", "source": "--scope"}]}},
            {"plugins": {"marketplaces": [{"name": "bad name", "source": "o/r"}]}},
            {"plugins": {"plugins": [{"name": "a@m", "enabled": "yes"}]}},
            {"other": {}},
        ):
            with self.subTest(block=block):
                self.with_plugins(block)
                with self.assertRaises(ProfileError):
                    load(self.profile_file, self.home)


class ApplyAndCheckTest(PluginBase):
    def apply_cmd(self, *flags):
        return quiet(cli.main, ["apply", "--profile", self.profile_dir, *flags])

    def test_apply_prints_the_lines_and_runs_nothing_by_default(self):
        code, out = self.apply_cmd()
        self.assertEqual(code, 0)
        self.assertIn("    claude plugin marketplace add owner/tools", out)
        self.assertIn("    claude plugin install a@tools", out)
        self.assertNotIn("d@tools", out)
        self.assertEqual(self.calls(), [])

    def test_install_plugins_runs_marketplaces_first_then_installs(self):
        code, out = self.apply_cmd("--install-plugins")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls(), [
            "plugin marketplace add owner/tools",
            "plugin marketplace add https://example.invalid/e.git",
            "plugin install a@tools",
            "plugin install b@tools",
            "plugin install c@extras",
        ])

    def test_install_plugins_failure_exits_nonzero_and_says_why(self):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_FAIL": "1"}):
            code, out = self.apply_cmd("--install-plugins")
        self.assertEqual(code, 1)
        self.assertIn("failed  claude plugin install a@tools (boom)", out)

    def test_dry_run_with_install_plugins_only_lists(self):
        code, out = self.apply_cmd("--dry-run", "--install-plugins")
        self.assertEqual(code, 0)
        self.assertIn("would run:", out)
        self.assertEqual(self.calls(), [])

    def test_apply_is_silent_when_everything_is_installed(self):
        self.installed([("a@tools", True), ("b@tools", True), ("c@extras", True)])
        self.markets(["tools", "extras"])
        self.assertNotIn("claude plugin", self.apply_cmd()[1])

    def test_without_the_cli_apply_says_to_install_it_and_install_plugins_does_nothing(self):
        os.unlink(os.path.join(self.bin, "claude"))
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            code, out = self.apply_cmd("--install-plugins")
        self.assertEqual(code, 0)
        self.assertIn("install the claude CLI first", out)
        self.assertEqual(self.calls(), [])

    def test_check_warns_once_per_missing_enabled_plugin(self):
        self.apply()
        self.installed([("a@tools", True), ("b@tools", False)])
        warned = {n: r for n, r in self.check().items() if r.status == "WARN" and n.startswith("Claude plugin")}
        self.assertEqual(sorted(warned), ["Claude plugin b@tools is installed and enabled", "Claude plugin c@extras is installed and enabled"])
        self.assertIn("claude plugin enable b@tools", warned["Claude plugin b@tools is installed and enabled"].detail)
        self.assertIn("claude plugin install c@extras", warned["Claude plugin c@extras is installed and enabled"].detail)
        self.assertEqual([n for n, r in self.check().items() if r.status == "FAIL"], [])

    def test_check_passes_when_all_are_installed(self):
        self.apply()
        self.installed([("a@tools", True), ("b@tools", True), ("c@extras", True)])
        self.assertEqual(self.check()["every enabled Claude plugin is installed"].status, "PASS")

    def test_import_manual_steps_include_the_plugin_lines(self):
        steps = "\n".join(finish.manual_steps(load(self.profile_file, self.home), finish.Env(self.home, None)))
        self.assertIn("claude plugin install b@tools", steps)


class HookBinaryTest(SandboxTest):
    def cfg(self, script="/opt/gone/script.sh", **extra):
        raw = read_json(self.profile_file)
        raw["cursor_hooks"]["extra"] = [
            {"event": "sessionStart", "command": "/opt/gone/tool session"},
            {"event": "stop", "command": f"bash {script} arg"},
            {"event": "stop", "command": "/bin/sh -c 'echo hi'"},
            {"event": "preToolUse", "command": "./hooks/relative.sh"},
        ]
        raw.update(extra)
        write_json(self.profile_file, raw)
        return load(self.profile_file, self.home)

    def test_missing_lists_builtin_and_extra_commands_with_where(self):
        p = self.cfg()
        present = {"jq", "rtk", "bash", "/bin/sh"}
        with mock.patch.object(hooks, "_found", lambda name, home: name in present):
            lost = hooks.missing(p.cursor_hooks, self.home)
        self.assertEqual(lost, [
            ("code-review-graph", "built-in code-review-graph hook"),
            ("tool", "cursor_hooks.extra sessionStart"),
            ("script.sh", "cursor_hooks.extra stop"),
        ])

    def test_install_hint_from_the_profile_else_generic(self):
        p = self.cfg(integrations={"install_hints": {"tool": "brew install the-tool"}})
        self.assertEqual(hooks.hint("tool", p.install_hints), "brew install the-tool")
        self.assertEqual(hooks.hint("other", p.install_hints), hooks.GENERIC_HINT)

    def test_check_and_import_steps_warn_per_missing_command(self):
        script = os.path.join(self.home, "s.sh")
        write(script, "x")
        p = self.cfg(script=script, integrations={"install_hints": {"tool": "brew install the-tool"}})
        self.apply()
        with mock.patch.object(hooks, "_found", lambda name, home: os.path.basename(name) != "tool"):
            warned = {n: r for n, r in self.check().items() if r.status == "WARN"}
            steps = "\n".join(finish.manual_steps(p, finish.Env(self.home, None)))
        self.assertEqual(list(warned), ["Cursor hook command tool is installed"])
        self.assertIn("brew install the-tool", warned["Cursor hook command tool is installed"].detail)
        self.assertIn("Cursor hook command tool not found (cursor_hooks.extra sessionStart): brew install the-tool.", steps)

    def test_script_argument_only_needs_to_exist(self):
        script = os.path.join(self.home, "s.sh")
        write(script, "x")
        raw = read_json(self.profile_file)
        raw["cursor_hooks"].update({"instructions": False, "rtk": False, "code_review_graph": False})
        raw["cursor_hooks"]["extra"] = [{"event": "stop", "command": f"bash {script}"}]
        write_json(self.profile_file, raw)
        p = load(self.profile_file, self.home)
        with mock.patch.object(hooks, "_found", lambda name, home: True):
            self.assertEqual(hooks.missing(p.cursor_hooks, self.home), [])

    def test_real_lookup_uses_path_and_absolute_paths(self):
        tool = os.path.join(self.home, "bin", "mytool")
        write(tool, "#!/bin/sh\n")
        self.assertFalse(hooks._found(tool, self.home))
        os.chmod(tool, 0o755)
        self.assertTrue(hooks._found(tool, self.home))
        self.assertFalse(hooks._found("mytool", self.home))
        with mock.patch.dict(os.environ, {"PATH": os.path.dirname(tool)}):
            self.assertTrue(hooks._found("mytool", self.home))


class WizardTest(PluginBase):
    def run_wizard(self, script, profile):
        return run_setup_quiet(setup_args(profile, no_apply=True), self.home, input_fn=script, which=lambda _n: None)

    def test_wizard_offers_the_plugins_found_in_claude_settings(self):
        write(os.path.join(self.home, ".claude", "settings.json"), json.dumps({
            "enabledPlugins": {"x@m1": True, "off@m1": False},
            "extraKnownMarketplaces": {"m1": {"source": {"source": "github", "repo": "o/r"}}},
        }))
        profile = os.path.join(self.home, "new-profile")
        script = Script((r"Choose numbers.*\[", "1"), (r"Record them", "y"), (r"Add a plugin", "y@m2"), (r"Where is marketplace m2", "o/m2"))
        code, out = self.run_wizard(script, profile)
        self.assertEqual(code, 0, out)
        raw = read_json(os.path.join(profile, "profile.json"))
        self.assertEqual(raw["claude"]["plugins"], {
            "marketplaces": [{"name": "m1", "source": "o/r"}, {"name": "m2", "source": "o/m2"}],
            "plugins": [{"name": "x@m1", "enabled": True}, {"name": "y@m2", "enabled": True}],
        })

    def test_no_plugins_means_no_claude_key(self):
        profile = os.path.join(self.home, "new-profile")
        code, out = self.run_wizard(Script((r"Choose numbers.*\[", "1")), profile)
        self.assertEqual(code, 0, out)
        self.assertNotIn("claude", read_json(os.path.join(profile, "profile.json")))

    def test_answers_file_can_carry_plugins(self):
        answers = os.path.join(self.home, "answers.json")
        write(answers, json.dumps({"harnesses": ["claude"], "plugins": {
            "marketplaces": [{"name": "m", "source": "o/r"}], "entries": [{"name": "p@m", "enabled": True}]}}))
        profile = os.path.join(self.home, "p2")
        code, out = run_setup_quiet(setup_args(profile, answers=answers, no_apply=True), self.home, which=lambda _n: None)
        self.assertEqual(code, 0, out)
        raw = read_json(os.path.join(profile, "profile.json"))
        self.assertEqual(raw["claude"]["plugins"]["plugins"], [{"name": "p@m", "enabled": True}])


if __name__ == "__main__":
    unittest.main()
