import glob
import os
import re
from dataclasses import dataclass

from . import hooks, plugins
from .adapters.artifacts import LINK_NAME
from .adapters.claude import IMPORT_LINE
from .env import Env
from .links import Linker
from .profile import load
from .repos import checkouts, git, git_checkouts, memory_key, repo_name, worktrees

SKILL_DIRS = (".agents/skills", ".claude/skills", ".cursor/skills")
SCAN_LIMIT = 1_000_000
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".webm", ".mov", ".zip", ".pdf", ".woff", ".woff2", ".ico"}


@dataclass
class Result:
    status: str
    name: str
    detail: str = ""


def real(path):
    return os.path.realpath(path)


def resolves_to(path, target):
    return os.path.lexists(path) and os.path.exists(target) and real(path) == real(target)


def inside(path, folder):
    path, folder = real(path), real(folder)
    return path == folder or path.startswith(folder + os.sep)


def read_text(path):
    with open(path, errors="replace") as f:
        return f.read()


def read_lines(path):
    return read_text(path).splitlines()


def scan_files(roots):
    """Text files under the roots, following links once per real folder."""
    seen = set()
    for root in roots:
        if not os.path.exists(root):
            continue
        if os.path.isfile(root):
            yield root
            continue
        for folder, dirs, files in os.walk(root, followlinks=True):
            key = real(folder)
            if key in seen:
                dirs[:] = []
                continue
            seen.add(key)
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
            for name in files:
                path = os.path.join(folder, name)
                if os.path.splitext(name)[1].lower() in BINARY:
                    continue
                try:
                    if os.path.getsize(path) <= SCAN_LIMIT:
                        yield path
                except OSError:
                    continue


def grep(paths, pattern, flags=0):
    rx = re.compile(pattern, flags)
    hits = []
    for path in scan_files(paths):
        try:
            with open(path, errors="replace") as f:
                if rx.search(f.read()):
                    hits.append(path)
        except OSError:
            continue
    return hits


def short(path, home):
    return path.replace(home, "~", 1) if path.startswith(home) else path


class Checker:
    def __init__(self, p, home):
        self.p = p
        self.home = home
        self.env = Env(home, Linker(True))
        self.hub = self.env.hub
        self.results = []

    def add(self, status, name, detail=""):
        self.results.append(Result(status, name, detail))

    def ok(self, cond, name, detail=""):
        self.add("PASS", name) if cond else self.add("FAIL", name, detail)

    def skip(self, name, why):
        self.add("SKIP", name, why)

    def warn(self, name, detail):
        self.add("WARN", name, detail)

    def hub_path(self, *parts):
        return os.path.join(self.hub, *parts)

    def run(self):
        self.ok(os.path.isfile(self.p.file), "profile.json exists")
        self.instructions()
        self.rules()
        self.harnesses()
        self.hub_links()
        self.skills()
        self.cursor_hooks()
        self.hook_binaries()
        self.rendered_files()
        self.claude_plugins()
        self.artifacts()
        self.memory()
        self.stale_and_probe()
        self.bot()
        return self.results

    def instructions(self):
        p = self.p
        if not p.instructions:
            return
        self.ok(resolves_to(self.hub_path("AGENTS.md"), p.instructions), "~/.agents/AGENTS.md is the profile file")
        lines = [ln for ln in read_lines(p.instructions) if ln.strip() and ln != "---"]
        dupes = sorted({ln for ln in lines if lines.count(ln) > 1})
        self.ok(not dupes, "AGENTS.md has no duplicated lines", f"{len(dupes)} repeated, first: {dupes[:1]}")

    def rules(self):
        p = self.p
        if p.rules_dir:
            self.ok(resolves_to(self.hub_path("rules"), p.rules_dir), "~/.agents/rules is the profile rules folder")
            bad = []
            for name in sorted(os.listdir(p.rules_dir)):
                path = os.path.join(p.rules_dir, name)
                if os.path.islink(path) and not (os.path.exists(path) and inside(path, p.base)):
                    bad.append(name)
            self.ok(not bad, "every rules link resolves inside the profile", "broken or outside: " + ", ".join(bad))
        for f in p.rules:
            self.ok(os.path.isfile(f) and not (os.path.islink(f) and not inside(f, p.base)),
                    f"rule {os.path.basename(f)} is a real file in the profile")

    def harnesses(self):
        p, home = self.p, self.home
        if "claude" in p.harnesses and p.instructions:
            claude_md = os.path.join(home, ".claude", "CLAUDE.md")
            self.ok(os.path.isfile(claude_md) and IMPORT_LINE in read_lines(claude_md),
                    "~/.claude/CLAUDE.md imports ~/.agents/AGENTS.md")
        for name, folder in (("commands_dir", "commands"), ("agents_dir", "agents")):
            src = getattr(p, name)
            if not src:
                continue
            for h in ("claude", "cursor"):
                if h in p.harnesses:
                    self.ok(resolves_to(os.path.join(home, f".{h}", folder), src), f"~/.{h}/{folder} is the profile folder")
        if "cursor" in p.harnesses and (p.rules_dir or p.rules):
            self.ok(resolves_to(os.path.join(home, ".cursor", "rules"), self.env.rules_source(p)),
                    "~/.cursor/rules links to the profile rules")
        if "codex" in p.harnesses and p.instructions:
            self.ok(resolves_to(os.path.join(home, ".codex", "AGENTS.md"), p.instructions), "Codex reads AGENTS.md (~/.codex/AGENTS.md)")
        if "antigravity" in p.harnesses:
            self.antigravity()

    def antigravity(self):
        p, home = self.p, self.home
        cfg = os.path.join(home, ".gemini", "config")
        names = (["agents"] if p.instructions else []) + [os.path.splitext(os.path.basename(f))[0] for f in p.rules]
        missing = [n for n in names if not os.path.exists(os.path.join(cfg, "rules", n + ".md"))]
        self.ok(not missing, "Antigravity reads AGENTS.md and the rules (~/.gemini/config/rules)", "missing: " + ", ".join(missing))
        self.ok(resolves_to(os.path.join(cfg, "skills"), self.hub_path("skills")), "Antigravity sees ~/.agents/skills (~/.gemini/config/skills)")
        t3 = sorted(glob.glob(os.path.join(home, ".t3", "userdata", "providers", "antigravity", "*", "config")))
        if not t3:
            self.skip("Antigravity T3 mirror rules link", "no T3 Antigravity config folder")
        for folder in t3:
            self.ok(resolves_to(os.path.join(folder, "rules"), os.path.join(cfg, "rules")), f"T3 Antigravity rules link ({short(folder, home)})")

    def hub_links(self):
        p = self.p
        for attr, name in (("scripts_dir", "scripts"), ("memory_dir", "memory"), ("projects_dir", "projects")):
            src = getattr(p, attr)
            if src:
                self.ok(resolves_to(self.hub_path(name), src), f"~/.agents/{name} is the profile folder")
        for link in p.links:
            self.ok(resolves_to(link.dest, link.src), f"link {short(link.dest, self.home)}")
        bad = []
        for s in p.skills:
            hub, claude = s.hub_dest(self.hub), os.path.join(self.home, ".claude", "skills", s.name)
            if not os.path.isfile(os.path.join(hub, "SKILL.md")) or (
                "claude" in p.harnesses and not os.path.isfile(os.path.join(claude, "SKILL.md"))
            ):
                bad.append(s.name)
        if p.skills:
            self.ok(not bad, "every profile skill is linked for the hub and Claude", "missing: " + ", ".join(bad))

    def skills(self):
        p, home = self.p, self.home
        hub_skills = self.hub_path("skills")
        names = sorted(os.listdir(hub_skills)) if os.path.isdir(hub_skills) else []
        if "claude" in p.harnesses:
            missing = [n for n in names if not os.path.exists(os.path.join(home, ".claude", "skills", n))]
            self.ok(not missing, "every ~/.agents skill is visible to Claude Code", "missing: " + ", ".join(missing))
        for name in p.check.required_skills:
            self.ok(os.path.isfile(self.hub_path("skills", name, "SKILL.md")), f"required skill {name} exists")

        allowed = set(p.check.allow_duplicate_skills)
        dupes = []
        for main in git_checkouts(p.code_roots):
            for sub in SKILL_DIRS:
                folder = os.path.join(main, sub)
                if not os.path.isdir(folder):
                    continue
                for n in sorted(set(os.listdir(folder)) & set(names) - allowed):
                    label = f"{n} ({os.path.basename(main)})"
                    if not inside(os.path.join(folder, n), hub_skills) and label not in dupes:
                        dupes.append(label)
        self.add("WARN" if dupes else "PASS", "no skill name exists both in the hub and in a checkout",
                 "with both active the agent may pick either: " + ", ".join(dupes) if dupes else "")

        unbacked = []
        for folder in (hub_skills, os.path.join(home, ".claude", "skills")):
            if not os.path.isdir(folder):
                continue
            for n in sorted(os.listdir(folder)):
                path = os.path.join(folder, n)
                if os.path.isfile(os.path.join(path, "SKILL.md")) and not self.backed_up(path) and n not in unbacked:
                    unbacked.append(n)
        self.add("WARN" if unbacked else "PASS", "every linked skill is in git or in the profile",
                 "not backed up: " + ", ".join(unbacked) if unbacked else "")

    def backed_up(self, path):
        target = real(path)
        if inside(target, self.p.base):
            return True
        if os.path.isfile(target):
            target = os.path.dirname(target)
        return bool(git(target, "ls-files", "--", "."))

    def cursor_hooks(self):
        p = self.p
        if p.cursor_hooks is None or "cursor" not in p.harnesses:
            return
        cursor = os.path.join(self.home, ".cursor")
        path = os.path.join(cursor, "hooks.json")
        same = os.path.isfile(path) and not os.path.islink(path) and read_text(path) == hooks.render(p.cursor_hooks)
        self.ok(same, "~/.cursor/hooks.json matches the profile (rerun apply)")
        stale = []
        for name, text in hooks.scripts(p.cursor_hooks, p.file).items():
            script = os.path.join(cursor, "hooks", name)
            if not (os.path.isfile(script) and os.access(script, os.X_OK) and read_text(script) == text):
                stale.append(name)
        self.ok(not stale, "Cursor hook scripts are installed and current", "stale: " + ", ".join(stale))

    def hook_binaries(self):
        p = self.p
        if p.cursor_hooks is None or "cursor" not in p.harnesses:
            return
        lost = hooks.missing(p.cursor_hooks, self.home)
        for name, where in lost:
            self.warn(f"Cursor hook command {name} is not installed", f"needed by {where}: {hooks.hint(name, p.install_hints)}")
        if not lost:
            self.add("PASS", "every command the Cursor hooks call is installed")

    def rendered_files(self):
        p = self.p
        wanted = []
        if "antigravity" in p.harnesses and p.antigravity_hooks:
            wanted.append((p.antigravity_hooks, os.path.join(self.home, ".gemini", "config", "hooks.json")))
        if "codex" in p.harnesses and p.codex_config:
            wanted.append((p.codex_config, os.path.join(self.home, ".codex", "config.toml")))
        for src, dest in wanted:
            same = os.path.isfile(src) and os.path.isfile(dest) and read_text(dest) == self.env.render(read_text(src))
            name = f"{short(dest, self.home)} matches the profile"
            if same:
                self.add("PASS", name)
            else:
                self.warn(name, "another tool may have rewritten it; keep the profile copy and rerun apply, or copy the change into the profile")

    def claude_plugins(self):
        p = self.p
        if p.claude_plugins is None or "claude" not in p.harnesses or not any(on for _, on in p.claude_plugins.plugins):
            return
        pl = plugins.plan(p.claude_plugins)
        lost = pl.install + pl.enable
        for name in lost:
            how = "enable" if name in pl.enable else "install"
            self.warn(f"Claude plugin {name} is not {'enabled' if name in pl.enable else 'installed'}", f"{'' if pl.cli else 'claude CLI not found or unreadable; '}run: claude plugin {how} {name}")
        if not lost:
            self.add("PASS", "every enabled Claude plugin is installed")

    def artifacts(self):
        p = self.p
        if not p.projects_dir:
            return
        if not os.path.isdir(p.projects_dir):
            self.warn("project notes folder exists", f"{short(p.projects_dir, self.home)} is missing: restore the notes with import --notes <zip>")
            return
        repos = sorted(d for d in os.listdir(p.projects_dir) if os.path.isdir(os.path.join(p.projects_dir, d)))
        found = {}
        for main in git_checkouts(p.code_roots):
            found.setdefault(repo_name(main), main)
        for repo in repos:
            if repo in p.artifacts_exclude:
                continue
            notes = os.path.join(p.projects_dir, repo)
            self.ok(os.path.isfile(os.path.join(notes, "README.md")), f"{repo}: .artifacts index exists")
            main = found.get(repo)
            if not main:
                self.skip(f"{repo}: .artifacts links, git exclude and checkout cleanliness", "no checkout under the code roots")
                continue
            self.repo_checks(repo, main, notes)

    def repo_checks(self, repo, main, notes):
        p = self.p
        common = git(main, "rev-parse", "--git-common-dir") or ".git"
        common = common if os.path.isabs(common) else os.path.join(main, common)
        exclude = os.path.join(common, "info", "exclude")
        self.ok(os.path.isfile(exclude) and "/" + LINK_NAME in read_lines(exclude), f"{repo}: info/exclude ignores /{LINK_NAME}")
        bad = []
        for wt in worktrees(main) or [main]:
            if not os.path.isdir(wt):
                continue
            if not resolves_to(os.path.join(wt, LINK_NAME), notes):
                bad.append(wt)
            claude = os.path.join(wt, ".claude")
            if os.path.isdir(claude) and any(
                os.path.islink(os.path.join(claude, n)) and inside(os.path.join(claude, n), notes) for n in os.listdir(claude)
            ):
                bad.append(wt + "(.claude-link)")
        self.ok(not bad, f"{repo}: every worktree has {LINK_NAME} and no old .claude links", "bad: " + " ".join(bad))
        status = git(main, "status", "--porcelain", LINK_NAME)
        self.ok(status == "", f"{repo}: {LINK_NAME} is invisible to git status")
        stray = []
        for rel in p.check.personal_paths:
            for flags in (("--others", "--exclude-standard"), ("--others", "--ignored", "--exclude-standard")):
                stray += (git(main, "ls-files", *flags, "--", rel) or "").split()
        stray += [rel for rel in p.check.personal_files if os.path.lexists(os.path.join(main, rel))]
        if p.check.personal_paths or p.check.personal_files:
            self.ok(not stray, f"{repo}: no personal rules, skills or commands inside the main checkout", "found: " + " ".join(sorted(set(stray))))

    def memory(self):
        p = self.p
        if not p.memory_dir:
            return
        for name in sorted(os.listdir(p.memory_dir)):
            folder = os.path.join(p.memory_dir, name)
            index = os.path.join(folder, "MEMORY.md")
            if not os.path.isfile(index):
                continue
            broken = []
            for line in read_lines(index):
                for rel in re.findall(r"\]\(\./([^)]+)\)", line):
                    if not os.path.isfile(os.path.join(folder, rel)):
                        broken.append(rel)
            self.ok(not broken, f"every {name}/MEMORY.md link resolves", "broken: " + ", ".join(broken))
        if "claude" not in p.harnesses:
            return
        for checkout in checkouts(p.code_roots):
            name = os.path.basename(checkout)
            if os.path.isdir(os.path.join(p.memory_dir, name)):
                dest = os.path.join(self.home, ".claude", "projects", memory_key(checkout), "memory")
                self.ok(resolves_to(dest, os.path.join(p.memory_dir, name)), f"Claude project memory for {name} is linked")
        if not any(os.path.isdir(os.path.join(p.memory_dir, os.path.basename(c))) for c in checkouts(p.code_roots)):
            self.skip("Claude project memory links", "no checkout matches a memory folder")

    def stale_and_probe(self):
        p = self.p
        if p.check.probe_marker:
            hits = grep([self.hub], re.escape(p.check.probe_marker))
            self.ok(not hits, "probe answer key is not reachable under ~/.agents", "found in: " + " ".join(short(h, self.home) for h in hits))
        if p.check.stale_patterns:
            roots = [os.path.join(p.base, d) for d in ("skills", "memory")]
            roots += [p.instructions, p.projects_dir] if p.instructions or p.projects_dir else []
            hits = grep([r for r in roots if r], "|".join(f"(?:{x})" for x in p.check.stale_patterns))
            self.ok(not hits, "no stale notes paths in skills, memory or notes", "in: " + " ".join(short(h, self.home) for h in hits))

    def bot(self):
        b = self.p.bot
        if not b:
            return
        if not os.path.isfile(b.brief):
            self.skip("bot brief loads ~/.agents/AGENTS.md", f"no brief at {short(b.brief, self.home)}")
            return
        self.ok(any("~/.agents/AGENTS.md" in ln for ln in read_lines(b.brief)), "bot brief loads ~/.agents/AGENTS.md")
        if self.p.check.stale_patterns and os.path.isfile(b.policy):
            hits = grep([b.policy], "|".join(f"(?:{x})" for x in self.p.check.stale_patterns))
            self.ok(not hits, "bot policy has no stale notes path")


def run(profile_file, home):
    return Checker(load(profile_file, home), home).run()


def failed(results):
    return sum(1 for r in results if r.status == "FAIL")


def format_result(r):
    return f"{r.status:<6}{r.name} ({r.detail})" if r.detail else f"{r.status:<6}{r.name}"
