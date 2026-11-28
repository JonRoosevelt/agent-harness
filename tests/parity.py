#!/usr/bin/env python3
"""Run `apply` in a sandbox HOME and diff the resulting link map against a reference map.

Reference files hold one `path -> target` per line (the format of a `find -type l` listing).
Real-HOME and sandbox-HOME prefixes are both rewritten to `$HOME`; relative targets are resolved
against their link's folder, so `../../x` and the absolute form compare equal.

Fixture (JSON, all keys optional), paths relative to HOME:
  dirs    folders to create
  repos   git checkouts to create, each with an `origin` remote named after its folder
  mirror  paths symlinked from the real HOME into the sandbox, as read-only profile sources
"""
import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "agent-harness")


def key(path):
    return re.sub(r"[/.]", "-", path)


def build_norm(homes):
    homes = sorted(set(homes), key=len, reverse=True)

    def norm(text):
        for h in homes:
            text = text.replace(key(h), "$HOMEKEY")
        for h in homes:
            text = text.replace(h, "$HOME")
        return text

    return norm


def resolve(link, target):
    if target.startswith(("/", "$")):
        return os.path.normpath(target)
    return os.path.normpath(os.path.join(os.path.dirname(link), target))


def read_reference(files, norm):
    refs = {}
    for name in files:
        with open(name) as f:
            for line in f:
                if " -> " not in line:
                    continue
                path, target = line.rstrip("\n").split(" -> ", 1)
                path = norm(path)
                refs[path] = resolve(path, norm(target))
    return refs


def build_sandbox(home, real_home, fixture):
    for rel in fixture.get("dirs", []):
        os.makedirs(os.path.join(home, rel), exist_ok=True)
    for rel in fixture.get("repos", []):
        path = os.path.join(home, rel)
        os.makedirs(path)
        subprocess.run(["git", "init", "-q", path], check=True)
        remote = f"https://example.invalid/org/{os.path.basename(rel)}.git"
        subprocess.run(["git", "-C", path, "remote", "add", "origin", remote], check=True)
    mirrored = []
    for rel in fixture.get("mirror", []):
        dest = os.path.join(home, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.symlink(os.path.join(real_home, rel), dest)
        mirrored.append(dest)
    return mirrored


def collect_links(home, skip, norm):
    found = {}
    for folder, dirs, files in os.walk(home):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in dirs + files:
            path = os.path.join(folder, name)
            if os.path.islink(path) and path not in skip:
                p = norm(path)
                found[p] = resolve(p, norm(os.readlink(path)))
    return found


def run_apply(profile, home, *extra):
    env = {**os.environ, "HOME": home}
    return subprocess.run([sys.executable, CLI, "apply", "--profile", profile, *extra],
                          env=env, capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--real-home", required=True, help="HOME the reference was captured on")
    ap.add_argument("--reference", action="append", required=True, help="reference map file (repeatable)")
    ap.add_argument("--fixture", help="sandbox fixture JSON")
    ap.add_argument("--ignore", action="append", default=[], help="glob on normalized paths to leave out (repeatable)")
    ap.add_argument("--keep", action="store_true", help="keep the sandbox folder")
    args = ap.parse_args()

    fixture = json.load(open(args.fixture)) if args.fixture else {}
    sandbox = tempfile.mkdtemp(prefix="agent-harness-parity-")
    try:
        mirrored = build_sandbox(sandbox, args.real_home, fixture)
        norm = build_norm([args.real_home, sandbox, os.path.realpath(sandbox)])

        first = run_apply(args.profile, sandbox)
        sys.stdout.write(f"first apply (exit {first.returncode}):\n{first.stdout}{first.stderr}\n")
        second = run_apply(args.profile, sandbox)
        changed = [l for l in second.stdout.splitlines() if l.split(" ", 1)[0] in ("new", "update", "skip", "missing")]
        print(f"second apply: {len(changed)} changes (idempotent when 0)")

        produced = collect_links(sandbox, set(mirrored), norm)
        reference = read_reference(args.reference, norm)
        ignored = sorted(p for p in reference if any(fnmatch.fnmatch(p, g) for g in args.ignore))
        for p in ignored:
            del reference[p]

        only_ref = sorted(set(reference) - set(produced))
        only_got = sorted(set(produced) - set(reference))
        differ = sorted(p for p in set(reference) & set(produced) if reference[p] != produced[p])

        problems = []
        claude_md = os.path.join(sandbox, ".claude", "CLAUDE.md")
        if os.path.exists(claude_md) and open(claude_md).readline().strip() != "@~/.agents/AGENTS.md":
            problems.append("CLAUDE.md does not start with the import line")
        for rel in fixture.get("repos", []):
            repo = os.path.join(sandbox, rel)
            if os.path.islink(os.path.join(repo, ".artifacts")):
                exclude = open(os.path.join(repo, ".git", "info", "exclude")).read().splitlines()
                if "/.artifacts" not in exclude:
                    problems.append(f"{rel}: /.artifacts missing from info/exclude")

        print(f"\nreference links: {len(reference)} (+{len(ignored)} ignored), produced links: {len(produced)}")
        for p in ignored:
            print(f"ignored   {p}")
        for p in only_ref:
            print(f"- only in reference: {p} -> {reference[p]}")
        for p in only_got:
            print(f"+ only produced:     {p} -> {produced[p]}")
        for p in differ:
            print(f"~ target differs:    {p}\n    reference {reference[p]}\n    produced  {produced[p]}")
        for p in problems:
            print(f"! {p}")
        diffs = len(only_ref) + len(only_got) + len(differ) + len(problems) + len(changed)
        print(f"\nPARITY: {diffs} difference(s)")
        return 1 if diffs else 0
    finally:
        if args.keep:
            print(f"sandbox kept at {sandbox}")
        else:
            shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
