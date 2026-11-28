#!/usr/bin/env python3
"""Snapshot of how a HOME is wired by agent-harness, as JSON with HOME normalised to $HOME.

Run it on two machines (or a machine and a container) and diff the outputs with --diff. Records the
links under the hub and each harness folder, the content each link resolves to (sha256, folders as a
sorted file list), the generated Cursor hooks, the CLAUDE.md import, the .artifacts link and its
exclude line in every checkout under the profile's code roots, `check` results and the Cursor User
Rules text the tool prints.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agent_harness import check as check_mod  # noqa: E402
from agent_harness import transfer  # noqa: E402
from agent_harness.adapters import cursor  # noqa: E402
from agent_harness.adapters.artifacts import LINK_NAME  # noqa: E402
from agent_harness.adapters.claude import IMPORT_LINE  # noqa: E402
from agent_harness.env import Env  # noqa: E402
from agent_harness.profile import load  # noqa: E402
from agent_harness.repos import git, git_checkouts, memory_key  # noqa: E402

T3_ANTIGRAVITY = ".t3/userdata/providers/antigravity"
FLAT_DIRS = (".agents", ".agents/skills", ".claude", ".claude/skills", ".cursor", ".codex", ".gemini/config", ".gemini/config/rules")


class Snap:
    def __init__(self, home, profile_file):
        self.home = os.path.abspath(home)
        self.real_home = os.path.realpath(home)
        self.p = load(profile_file, self.home)
        self.projects = os.path.realpath(self.p.projects_dir) if self.p.projects_dir else ""
        self.links, self.content, self.files = {}, {}, {}

    def norm(self, text):
        for h in (self.real_home, self.home):
            text = text.replace(memory_key(h), "$HOMEKEY").replace(h, "$HOME")
        return re.sub(re.escape(T3_ANTIGRAVITY) + r"/[^/)\s]+", T3_ANTIGRAVITY + "/<id>", text)

    def hash_file(self, path, normalise=False):
        with open(path, "rb") as f:
            data = f.read()
        if normalise:
            data = self.norm(data.decode("utf-8", "replace")).encode()
        return hashlib.sha256(data).hexdigest()

    def lean_skip(self, path, name, is_dir):
        if name in transfer.SKIP_NAMES:
            return True
        inside = self.projects and (path + os.sep).startswith(self.projects + os.sep)
        return bool(inside) and transfer._skipped(name, is_dir, self.p.backup.lean_exclude)

    def digest(self, real):
        key = self.norm(real)
        if key in self.content:
            return key
        if os.path.isfile(real):
            self.content[key] = self.hash_file(real)
            return key
        listing = {}
        for folder, dirs, names in os.walk(real):
            dirs[:] = sorted(d for d in dirs if not self.lean_skip(os.path.join(folder, d), d, True))
            for d in list(dirs):
                full = os.path.join(folder, d)
                if os.path.islink(full):
                    listing[os.path.relpath(full, real)] = "-> " + self.norm(os.readlink(full))
                    dirs.remove(d)
            for n in sorted(names):
                full = os.path.join(folder, n)
                if self.lean_skip(full, n, False):
                    continue
                rel = os.path.relpath(full, real)
                listing[rel] = "-> " + self.norm(os.readlink(full)) if os.path.islink(full) else self.hash_file(full)
        self.files[key] = listing
        self.content[key] = hashlib.sha256(json.dumps(listing, sort_keys=True).encode()).hexdigest()
        return key

    def record(self, path):
        rel = self.norm(path)
        if not os.path.islink(path):
            return
        if not os.path.exists(path):
            self.links[rel] = "broken -> " + self.norm(os.readlink(path))
            return
        self.links[rel] = self.digest(os.path.realpath(path))

    def run(self):
        h = self.home
        for rel in FLAT_DIRS:
            folder = os.path.join(h, rel)
            if os.path.isdir(folder) and not os.path.islink(folder):
                for name in sorted(os.listdir(folder)):
                    self.record(os.path.join(folder, name))
        for path in sorted(glob.glob(os.path.join(h, ".claude", "projects", "*", "memory"))):
            self.record(path)
        for cfg in sorted(glob.glob(os.path.join(h, T3_ANTIGRAVITY, "*", "config"))):
            for name in sorted(os.listdir(cfg)):
                self.record(os.path.join(cfg, name))

        out = {"links": self.links}
        out["checkouts"] = self.checkouts()
        out["claude_md"] = self.claude_md()
        out["rendered"] = self.rendered()
        out["cursor_hooks"] = self.cursor_hooks()
        out["check"] = [f"{r.status} {self.norm(r.name)}" for r in check_mod.run(self.p.file, h)]
        steps = cursor.manual_steps(self.p, Env(h, None))
        out["cursor_user_rules"] = next((s for s in steps if "User Rules" in s), "")
        out["content"] = self.content
        out["files"] = self.files
        return out

    def checkouts(self):
        found = {}
        for top in git_checkouts(self.p.code_roots):
            link = os.path.join(top, LINK_NAME)
            common = git(top, "rev-parse", "--git-common-dir") or ".git"
            exclude = os.path.join(common if os.path.isabs(common) else os.path.join(top, common), "info", "exclude")
            excluded = os.path.isfile(exclude) and "/" + LINK_NAME in open(exclude).read().splitlines()
            if not (os.path.lexists(link) or excluded):
                continue
            self.record(link)
            found[self.norm(top)] = {"artifacts": self.links.get(self.norm(link), "missing"), "excluded": excluded}
        return found

    def claude_md(self):
        path = os.path.join(self.home, ".claude", "CLAUDE.md")
        if not os.path.isfile(path):
            return {"exists": False}
        lines = open(path).read().splitlines()
        return {"exists": True, "first_line": lines[0] if lines else "", "has_import": IMPORT_LINE in lines}

    def rendered(self):
        out = {}
        for src, rel in ((self.p.antigravity_hooks, ".gemini/config/hooks.json"), (self.p.codex_config, ".codex/config.toml")):
            path = os.path.join(self.home, rel)
            if src and os.path.isfile(path):
                out["~/" + rel] = self.hash_file(path, normalise=True)
        return out

    def cursor_hooks(self):
        out = {}
        path = os.path.join(self.home, ".cursor", "hooks.json")
        if os.path.isfile(path):
            out["hooks.json"] = json.load(open(path))
        folder = os.path.join(self.home, ".cursor", "hooks")
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                full = os.path.join(folder, name)
                if os.path.isfile(full):
                    out["hooks/" + name] = self.hash_file(full, normalise=True)
        return out


def diff(a, b):
    out = []
    for section in ("links", "checkouts", "claude_md", "rendered", "cursor_hooks", "cursor_user_rules", "check"):
        x, y = a.get(section), b.get(section)
        if section == "check":
            for line in sorted(set(x) - set(y)):
                out.append(f"check: only in A: {line}")
            for line in sorted(set(y) - set(x)):
                out.append(f"check: only in B: {line}")
            continue
        if not isinstance(x, dict):
            if x != y:
                out.append(f"{section}: differs\n  A: {x!r}\n  B: {y!r}")
            continue
        for k in sorted(set(x) | set(y)):
            if x.get(k) != y.get(k):
                out.append(f"{section}: {k}\n  A: {json.dumps(x.get(k))}\n  B: {json.dumps(y.get(k))}")
    for k in sorted(set(a["content"]) & set(b["content"])):
        if a["content"][k] == b["content"][k]:
            continue
        fa, fb = a["files"].get(k), b["files"].get(k)
        if fa is None or fb is None:
            out.append(f"content: {k} differs")
            continue
        for rel in sorted(set(fa) | set(fb)):
            if fa.get(rel) != fb.get(rel):
                out.append(f"content: {k}/{rel}\n  A: {fa.get(rel)}\n  B: {fb.get(rel)}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", default=os.path.expanduser("~"))
    ap.add_argument("--profile", default="~/.agent-profile")
    ap.add_argument("-o", "--output", help="write the JSON here (default: stdout)")
    ap.add_argument("--diff", nargs=2, metavar=("A", "B"), help="compare two snapshot files instead")
    args = ap.parse_args()
    if args.diff:
        a, b = (json.load(open(f)) for f in args.diff)
        lines = diff(a, b)
        print("\n".join(lines) if lines else "no differences")
        return 1 if lines else 0
    profile = os.path.join(args.profile.replace("~", args.home, 1), "profile.json")
    text = json.dumps(Snap(args.home, profile).run(), indent=1, sort_keys=True)
    if args.output:
        with open(args.output, "w") as f:
            f.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
