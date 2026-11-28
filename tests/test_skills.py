import json
import os
import subprocess
import tempfile
import unittest

from agent_harness import rulesrc, skillsrc
from agent_harness.apply import run
from agent_harness.fetch import Remote, parse_remote
from agent_harness.skillsrc import NeedPick, SkillError
from fixtures import ROOT, FakeFetcher, Script, make_home, make_tree, run_setup_quiet, setup_args, write, write_json

SHA = "c" * 40
NO_BINARIES = lambda _name: None


def git_repo(path, files):
    make_tree(path, files)
    subprocess.run(["git", "init", "-q", path], check=True)
    subprocess.run(["git", "-C", path, "add", "-fA"], check=True)
    return path


def load(path):
    with open(path) as f:
        return json.load(f)


class SkillBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = make_home(self.tmp.name)
        self.profile = os.path.join(self.home, ".agent-profile")
        os.makedirs(self.profile)
        self.ctx = skillsrc.Ctx(self.home, self.profile)
        self.remote_repo = make_tree(os.path.join(self.tmp.name, "remote"), {
            "skills/alpha/SKILL.md": "alpha", "skills/alpha/ref.md": "ref", "skills/beta/SKILL.md": "beta", "docs/x.md": "x",
        })
        self.fetcher = FakeFetcher({"owner/repo": (self.remote_repo, SHA)})


class ParseRemoteTest(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(parse_remote("o/r"), Remote("o/r"))
        self.assertEqual(parse_remote("o/r/skills/x"), Remote("o/r", subpath="skills/x"))
        self.assertEqual(parse_remote("https://github.com/o/r"), Remote("o/r"))
        self.assertEqual(parse_remote("https://github.com/o/r/tree/main/a/b"), Remote("o/r", subpath="a/b", ref="main"))
        self.assertEqual(parse_remote("git@github.com:o/r.git"), Remote("o/r"))
        self.assertEqual(parse_remote("git@git.example.invalid:o/r.git"), Remote("o/r", url="git@git.example.invalid:o/r.git"))
        for local in ("~/x/y", "./a/b", "/a/b", "caveman"):
            self.assertIsNone(parse_remote(local))


class RemoteResolutionTest(SkillBase):
    def test_listing_names_every_skill_folder(self):
        _, found = skillsrc.list_remote(Remote("owner/repo"), self.fetcher)
        self.assertEqual(found, {"alpha": "skills/alpha", "beta": "skills/beta"})

    def test_several_skills_need_a_pick(self):
        with self.assertRaises(NeedPick) as cm:
            skillsrc.resolve_remote(Remote("owner/repo"), self.fetcher, self.profile)
        self.assertEqual(cm.exception.names, ["alpha", "beta"])

    def test_pick_vendors_the_folder_and_records_source_and_commit(self):
        [entry] = skillsrc.resolve_remote(Remote("owner/repo"), self.fetcher, self.profile, ["alpha"])
        self.assertEqual(entry, {"name": "alpha", "source": {
            "kind": "github", "repo": "owner/repo/skills/alpha", "sha": SHA, "path": "vendor/skills/alpha"}})
        self.assertTrue(os.path.isfile(os.path.join(self.profile, "vendor", "skills", "alpha", "ref.md")))
        self.assertFalse(os.path.exists(os.path.join(self.profile, "vendor", "skills", "beta")))

    def test_subpath_to_one_skill_needs_no_pick(self):
        [entry] = skillsrc.resolve_remote(Remote("owner/repo", subpath="skills/beta"), self.fetcher, self.profile)
        self.assertEqual(entry["source"]["repo"], "owner/repo/skills/beta")

    def test_unknown_pick_and_unknown_repo_are_errors(self):
        with self.assertRaises(SkillError):
            skillsrc.resolve_remote(Remote("owner/repo"), self.fetcher, self.profile, ["nope"])
        with self.assertRaises(SkillError):
            skillsrc.resolve_remote(Remote("ghost/repo"), self.fetcher, self.profile)

    def test_other_host_url_is_kept_on_the_entry(self):
        fetcher = FakeFetcher({"o/r": (self.remote_repo, SHA)})
        [entry] = skillsrc.resolve_remote(Remote("o/r", url="https://git.example.invalid/o/r.git"), fetcher, self.profile, ["beta"])
        self.assertEqual(entry["source"]["url"], "https://git.example.invalid/o/r.git")


class ClassifyTest(SkillBase):
    def test_loose_git_cli_and_plugin_skills(self):
        loose = os.path.join(self.home, ".claude", "skills", "loose")
        write(os.path.join(loose, "SKILL.md"), "x")
        team = git_repo(os.path.join(self.home, "code", "team"), {".claude/skills/teamskill/SKILL.md": "x", "tools/mine/SKILL.md": "x"})
        write(os.path.join(self.home, ".agents", "skills", "clisk", "SKILL.md"), "x")
        write_json(os.path.join(self.home, ".agents", ".skill-lock.json"),
                   {"skills": {"clisk": {"source": "owner/repo", "skillPath": "skills/clisk/SKILL.md"}}})
        cache = os.path.join(self.home, ".claude", "plugins", "cache", "mk", "pl", "1")
        write(os.path.join(cache, "skills", "ps", "SKILL.md"), "x")
        write(os.path.join(self.home, ".claude", "plugins", "marketplaces", "mk", "plugins", "pl", "skills", "ps", "SKILL.md"), "x")
        write_json(os.path.join(self.home, ".claude", "plugins", "installed_plugins.json"),
                   {"plugins": {"pl@mk": [{"installPath": cache, "gitCommitSha": SHA}]}})
        write_json(os.path.join(self.home, ".claude", "plugins", "known_marketplaces.json"), {"mk": {
            "source": {"source": "github", "repo": "o/mk"},
            "installLocation": os.path.join(self.home, ".claude", "plugins", "marketplaces", "mk")}})
        ctx = skillsrc.Ctx(self.home, self.profile)

        f = skillsrc.classify(loose, ctx)
        self.assertEqual((f.kind, f.action), ("loose", "move"))
        f = skillsrc.classify(os.path.join(team, ".claude", "skills", "teamskill"), ctx)
        self.assertEqual((f.kind, f.team, f.action), ("git", True, "skip"))
        f = skillsrc.classify(os.path.join(team, "tools", "mine"), ctx)
        self.assertEqual((f.kind, f.team, f.action), ("git", False, "link"))
        f = skillsrc.classify(os.path.join(self.home, ".agents", "skills", "clisk"), ctx)
        self.assertEqual((f.kind, f.action, f.entry["source"]["repo"]), ("cli", "record", "owner/repo/skills/clisk"))
        f = skillsrc.classify(os.path.join(cache, "skills", "ps"), ctx)
        self.assertEqual((f.kind, f.entry["source"]["repo"], f.entry["source"]["sha"]), ("plugin", "o/mk/plugins/pl/skills/ps", SHA))

    def test_a_symlink_into_the_profile_is_already_ours(self):
        mine = os.path.join(self.profile, "skills", "mine")
        write(os.path.join(mine, "SKILL.md"), "x")
        link = os.path.join(self.home, ".claude", "skills", "mine")
        os.makedirs(os.path.dirname(link))
        os.symlink(mine, link)
        self.assertEqual(skillsrc.classify(link, self.ctx).kind, "profile")

    def test_scan_dedupes_links_and_reports_name_clashes(self):
        loose = os.path.join(self.home, ".agents", "skills", "same")
        write(os.path.join(loose, "SKILL.md"), "x")
        os.makedirs(os.path.join(self.home, ".claude", "skills"))
        os.symlink(loose, os.path.join(self.home, ".claude", "skills", "same"))
        git_repo(os.path.join(self.home, "code", "team"), {".claude/skills/same/SKILL.md": "y"})
        found = skillsrc.scan(self.ctx, [os.path.join(self.home, "code")])
        self.assertEqual(sorted(f.kind for f in found), ["git", "loose"])
        self.assertEqual(list(skillsrc.duplicates(found)), ["same"])

    def test_moving_a_loose_folder_leaves_a_symlink_at_the_old_path(self):
        old = os.path.join(self.home, ".claude", "skills", "loose")
        write(os.path.join(old, "SKILL.md"), "keep me")
        f = skillsrc.classify(old, self.ctx)
        moves, notes = [], []
        entry = skillsrc.apply_found(f, "move", self.ctx, self.fetcher, notes, moves)
        self.assertEqual(entry["source"], {"kind": "local", "path": "skills/loose"})
        self.assertTrue(os.path.isdir(old) and not os.path.islink(old))
        skillsrc.execute_moves(moves, self.ctx, notes)
        self.assertTrue(os.path.islink(old))
        self.assertEqual(os.path.realpath(old), os.path.realpath(os.path.join(self.profile, "skills", "loose")))
        with open(os.path.join(old, "SKILL.md")) as fh:
            self.assertEqual(fh.read(), "keep me")
        self.assertIn("MOVE", skillsrc.move_notice(f, self.ctx))

    def test_record_pins_the_current_head_when_the_lock_has_no_commit(self):
        entry = {"name": "clisk", "source": {"kind": "github", "repo": "owner/repo/skills/clisk", "sha": "", "path": "vendor/skills/clisk"}}
        self.assertEqual(skillsrc.resolve_sha(entry, self.fetcher)["source"]["sha"], SHA)


class SearchTest(unittest.TestCase):
    OUTPUT = ("\x1b[38;5;250mInstall with npx skills add <owner/repo@skill>\x1b[0m\n\n"
              "\x1b[1mowner/repo@alpha\x1b[0m 1.2K installs\n\x1b[38;5;102m└ https://skills.example.invalid/owner/repo/alpha\x1b[0m\n\n"
              "other/set@beta 300 installs\n")

    def test_parses_the_skills_cli_listing(self):
        hits = skillsrc.search_cli("alpha", runner=lambda argv: self.OUTPUT)
        self.assertEqual(hits, [("owner/repo", "alpha", "1.2K"), ("other/set", "beta", "300")])

    def test_empty_search_says_so(self):
        with self.assertRaises(SkillError):
            skillsrc.search_cli("zzz", runner=lambda argv: "No skills found\n")


class SetupSkillsTest(SkillBase):
    def setup_with(self, skills, **kw):
        data = {"harnesses": ["claude"], "skills": {"entries": skills, "bundled": []}, "rules": {"entries": []}}
        path = write_json(os.path.join(self.tmp.name, "a.json"), data)
        return run_setup_quiet(setup_args(self.profile + "-new", answers=path, no_apply=True), self.home,
                               fetcher=kw.pop("fetcher", self.fetcher), which=NO_BINARIES)

    def names(self):
        return [s["name"] for s in load(os.path.join(self.profile + "-new", "profile.json"))["skills"]]

    def test_public_spec_with_pick_and_a_loose_folder_in_one_run(self):
        old = os.path.join(self.home, ".claude", "skills", "loose")
        write(os.path.join(old, "SKILL.md"), "x")
        code, out = self.setup_with([{"spec": "owner/repo", "pick": ["alpha"]}, old])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(), ["alpha", "loose"])
        self.assertTrue(os.path.islink(old))
        self.assertIn("left a symlink", out)
        self.assertTrue(os.path.isfile(os.path.join(self.profile + "-new", "skills", "loose", "SKILL.md")))

    def test_several_skills_without_pick_fail_and_move_nothing(self):
        old = os.path.join(self.home, ".claude", "skills", "loose")
        write(os.path.join(old, "SKILL.md"), "x")
        code, out = self.setup_with([old, "owner/repo"])
        self.assertEqual(code, 2)
        self.assertIn("alpha, beta", out)
        self.assertFalse(os.path.islink(old))

    def test_duplicate_names_keep_the_first_and_say_so(self):
        first = os.path.join(self.tmp.name, "a", "same")
        second = os.path.join(self.tmp.name, "b", "same")
        for p in (first, second):
            write(os.path.join(p, "SKILL.md"), p)
        git_repo(os.path.join(self.tmp.name, "a"), {"same/SKILL.md": "a"})
        git_repo(os.path.join(self.tmp.name, "b"), {"same/SKILL.md": "b"})
        code, out = self.setup_with([first, second])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(), ["same"])
        self.assertIn("listed twice", out)

    def test_git_repo_skill_is_linked_not_copied(self):
        repo = git_repo(os.path.join(self.tmp.name, "mine"), {"skills/tool/SKILL.md": "x"})
        code, out = self.setup_with([os.path.join(repo, "skills", "tool")])
        self.assertEqual(code, 0, out)
        [entry] = load(os.path.join(self.profile + "-new", "profile.json"))["skills"]
        self.assertEqual(entry["source"]["kind"], "local")
        self.assertTrue(os.path.isabs(os.path.expanduser(entry["source"]["path"])) or entry["source"]["path"].startswith("~"))
        self.assertFalse(os.path.exists(os.path.join(self.profile + "-new", "skills", "tool")))

    def test_resolved_entries_are_recorded_verbatim_without_touching_the_network(self):
        entry = {"name": "up", "source": {"kind": "github", "repo": "o/r/skills/up", "sha": SHA, "path": "vendor/skills/up"}}
        code, out = self.setup_with([entry], fetcher=FakeFetcher())
        self.assertEqual(code, 0, out)
        self.assertEqual(load(os.path.join(self.profile + "-new", "profile.json"))["skills"], [entry])

    def test_interactive_pick_dedupes_by_asking_which_wins(self):
        git_repo(os.path.join(self.home, "code", "team"), {".claude/skills/alpha/SKILL.md": "team"})
        write(os.path.join(self.home, ".claude", "skills", "alpha", "SKILL.md"), "mine")
        script = Script(
            (r"Which harnesses", "1"),
            (r"Folders holding your git checkouts \(to find", os.path.join(self.home, "code")),
            (r"Keep which alpha", "2"),
            (r"Add a skill", "owner/repo"),
            (r"Which to take", "beta"),
            (r"maintenance skills", "none"),
        )
        code, out = run_setup_quiet(setup_args(self.profile + "-new", no_apply=True), self.home,
                                    input_fn=script, fetcher=self.fetcher, which=NO_BINARIES)
        self.assertEqual(code, 0, out)
        self.assertIn("may load either one", out)
        self.assertEqual(self.names(), ["beta"])


class RulesTest(SkillBase):
    def rule_repos(self):
        root = os.path.join(self.tmp.name, "rules-src")
        return FakeFetcher({
            "JuliusBrussee/caveman": (make_tree(os.path.join(root, "c"), {".cursor/rules/caveman.mdc": "rule text", "LICENSE": "MIT License"}), SHA),
            "o/rules": (make_tree(os.path.join(root, "o"), {"r/style.mdc": "style"}), SHA),
        })

    def test_known_public_name_is_vendored_with_its_license(self):
        r = rulesrc.resolve_rule("caveman", self.home, self.rule_repos(), self.profile)
        self.assertEqual(r["file"], "rules/caveman.mdc")
        self.assertEqual(r["public"]["source"]["repo"], "JuliusBrussee/caveman/.cursor/rules/caveman.mdc")
        self.assertEqual(r["public"]["source"]["path"], "rules/caveman.mdc")
        with open(os.path.join(self.profile, "rules", "caveman.LICENSE")) as f:
            self.assertEqual(f.read(), "MIT License")

    def test_owner_repo_path_and_local_file(self):
        r = rulesrc.resolve_rule("o/rules/r/style.mdc", self.home, self.rule_repos(), self.profile)
        self.assertEqual(r["file"], "rules/style.mdc")
        mine = os.path.join(self.tmp.name, "mine.mdc")
        write(mine, "local")
        r = rulesrc.resolve_rule(mine, self.home, FakeFetcher(), self.profile)
        self.assertEqual(r, {"file": "rules/mine.mdc"})
        self.assertTrue(os.path.isfile(os.path.join(self.profile, "rules", "mine.mdc")))

    def test_unknown_rule_is_an_error(self):
        with self.assertRaises(SkillError):
            rulesrc.resolve_rule("nothing-like-it", self.home, FakeFetcher(), self.profile)
        self.assertFalse(rulesrc.understood("nothing-like-it", self.home))
        self.assertTrue(rulesrc.understood("ponytail", self.home))

    def test_setup_derives_rules_from_voice_and_engineering(self):
        data = {"harnesses": ["claude"], "voice": {"style": "caveman-lite"}, "engineering": {"simplest": True},
                "skills": {"bundled": []}}
        path = write_json(os.path.join(self.tmp.name, "a.json"), data)
        fetcher = self.rule_repos()
        fetcher.repos["DietrichGebert/ponytail"] = fetcher.repos["o/rules"]
        fetcher.repos["DietrichGebert/ponytail"] = (make_tree(os.path.join(self.tmp.name, "pt"), {".cursor/rules/ponytail.mdc": "p"}), SHA)
        code, out = run_setup_quiet(setup_args(self.profile + "-r", answers=path, no_apply=True), self.home, fetcher=fetcher, which=NO_BINARIES)
        self.assertEqual(code, 0, out)
        profile = load(os.path.join(self.profile + "-r", "profile.json"))
        self.assertEqual(profile["rules"]["files"], ["rules/caveman.mdc", "rules/ponytail.mdc"])
        self.assertEqual([r["name"] for r in profile["rules"]["public"]], ["caveman", "ponytail"])


class ApplyFetchTest(SkillBase):
    def profile_with(self, skill_path=None):
        skill = {"name": "alpha", "source": {"kind": "github", "repo": "owner/repo/skills/alpha", "sha": SHA}}
        if skill_path:
            skill["source"]["path"] = skill_path
        data = {"version": 1, "harnesses": ["claude"], "skills": [skill],
                "rules": {"dir": "rules", "files": ["rules/caveman.mdc"], "public": [{"name": "caveman", "source": {
                    "kind": "github", "repo": "JuliusBrussee/caveman/.cursor/rules/caveman.mdc", "sha": SHA, "path": "rules/caveman.mdc"}}]}}
        return write_json(os.path.join(self.profile, "profile.json"), data)

    def fetcher_all(self):
        rules = make_tree(os.path.join(self.tmp.name, "rr"), {".cursor/rules/caveman.mdc": "rule", "LICENSE": "MIT"})
        return FakeFetcher({"owner/repo": (self.remote_repo, SHA), "JuliusBrussee/caveman": (rules, SHA)})

    def test_apply_fetches_missing_copies_once_and_links_them(self):
        fetcher = self.fetcher_all()
        lk = run(self.profile_with(), self.home, fetcher=fetcher)
        self.assertEqual([a.status for a in lk.actions if a.status in ("fetch", "missing", "skip")], ["fetch", "fetch"])
        self.assertTrue(os.path.isfile(os.path.join(self.profile, "vendor", "skills", "alpha", "ref.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.profile, "rules", "caveman.LICENSE")))
        self.assertEqual(os.path.realpath(os.path.join(self.home, ".claude", "skills", "alpha")),
                         os.path.realpath(os.path.join(self.profile, "vendor", "skills", "alpha")))
        self.assertIn(("owner/repo", SHA), fetcher.calls)
        again = FakeFetcher()
        run(self.profile_with(), self.home, fetcher=again)
        self.assertEqual(again.calls, [])

    def test_failed_fetch_is_reported_missing_and_not_linked(self):
        lk = run(self.profile_with(), self.home, fetcher=FakeFetcher())
        details = [a.detail for a in lk.actions if a.status == "missing" and "fetch failed" in a.detail]
        self.assertEqual(len(details), 2)
        self.assertTrue(lk.failed)

    def test_dry_run_plans_the_fetch_without_writing(self):
        fetcher = self.fetcher_all()
        lk = run(self.profile_with(), self.home, dry_run=True, fetcher=fetcher)
        self.assertEqual(fetcher.calls, [])
        self.assertEqual([a.status for a in lk.actions if a.status == "fetch"], ["fetch", "fetch"])
        self.assertFalse(os.path.exists(os.path.join(self.profile, "vendor")))
        self.assertEqual([a for a in lk.actions if a.status == "missing"], [])


if __name__ == "__main__":
    unittest.main()


class PackagedDataTest(unittest.TestCase):
    def test_every_bundled_file_is_covered_by_package_data(self):
        import glob
        import re

        from agent_harness.setup import BUNDLED

        with open(os.path.join(ROOT, "pyproject.toml")) as f:
            globs = re.findall(r'"(data/[^"]+)"', f.read())
        pkg = os.path.join(ROOT, "agent_harness")
        covered = {p for g in globs for p in glob.glob(os.path.join(pkg, g))}
        files = [os.path.join(d, n) for d, _, names in os.walk(BUNDLED) for n in names]
        self.assertTrue(files)
        for path in files:
            self.assertIn(path, covered, f"{os.path.relpath(path, pkg)} would be missing from an installed copy")
