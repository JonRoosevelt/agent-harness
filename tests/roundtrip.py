#!/usr/bin/env python3
"""Export a real profile with --lean (no secrets), import it into a sandbox HOME through the zip's
bootstrap.sh with a local clone of this repo, then compare the sandbox hub against the real hub.

Parity means: the same paths under the hub, symlinks included, and the same content hash for every
file reached through them. Left out on purpose: media the lean export drops, folders the export never
packs (node_modules, .DS_Store) and links that leave the profile (they are listed, not compared).
"""
import argparse
import fnmatch
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agent_harness import transfer  # noqa: E402
from agent_harness.profile import load  # noqa: E402

HARNESS_LINK_DIRS = (".claude/skills", ".claude/commands", ".claude/agents", ".cursor", ".codex", ".gemini/config")


def hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(home, profile_base, lean_patterns, notes_dir):
    """Returns (links, content, external) for the hub under home."""
    hub = os.path.join(home, ".agents")
    profile_real = os.path.realpath(profile_base)
    links, content, external = {}, {}, []

    def norm(text):
        return text.replace(home, "$HOME")

    def skip(rel, name, is_dir):
        if name in transfer.SKIP_NAMES:
            return True
        in_notes = os.path.realpath(os.path.join(hub, rel)).startswith(os.path.realpath(notes_dir) + os.sep)
        return in_notes and transfer._skipped(name, is_dir, lean_patterns)

    def leaves_profile(path):
        resolved = os.path.realpath(path)
        return not (resolved == profile_real or resolved.startswith(profile_real + os.sep))

    seen = set()
    for folder, dirs, files in os.walk(hub, followlinks=True):
        real = os.path.realpath(folder)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        rel_folder = os.path.relpath(folder, hub)
        keep = []
        for d in sorted(dirs):
            rel = os.path.normpath(os.path.join(rel_folder, d))
            if skip(rel, d, True):
                continue
            path = os.path.join(folder, d)
            if os.path.islink(path) and leaves_profile(path):
                external.append(rel)
                continue
            if os.path.islink(path):
                links[rel] = norm(os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path))))
            content[rel] = "dir"
            keep.append(d)
        dirs[:] = keep
        for name in sorted(files):
            rel = os.path.normpath(os.path.join(rel_folder, name))
            if skip(rel, name, False):
                continue
            path = os.path.join(folder, name)
            if os.path.islink(path) and leaves_profile(path):
                external.append(rel)
                continue
            if os.path.islink(path):
                links[rel] = norm(os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path))))
                if not os.path.exists(path):
                    content[rel] = "broken"
                    continue
            content[rel] = hash_file(path)
    return links, content, external


def harness_links(home):
    out = {}
    for rel in HARNESS_LINK_DIRS:
        base = os.path.join(home, rel)
        if os.path.islink(base):
            out[rel] = os.path.realpath(base).replace(os.path.realpath(home), "$HOME")
        elif os.path.isdir(base):
            for name in os.listdir(base):
                path = os.path.join(base, name)
                if os.path.islink(path):
                    out[f"{rel}/{name}"] = os.path.realpath(path).replace(os.path.realpath(home), "$HOME")
    hooks = os.path.join(home, ".cursor", "hooks.json")
    if os.path.isfile(hooks):
        out[".cursor/hooks.json (sha256)"] = hash_file(hooks)
    return out


def diff(name, a, b, label_a="real", label_b="sandbox"):
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
    for k in only_a:
        print(f"  {name}: only in {label_a}: {k}")
    for k in only_b:
        print(f"  {name}: only in {label_b}: {k}")
    for k in changed:
        print(f"  {name}: differs: {k}\n      {label_a}: {a[k]}\n      {label_b}: {b[k]}")
    return len(only_a) + len(only_b) + len(changed)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="~/.agent-profile")
    ap.add_argument("--keep", action="store_true", help="keep the sandbox folder")
    args = ap.parse_args()

    real_home = os.path.expanduser("~")
    profile_file = os.path.join(os.path.expanduser(args.profile), "profile.json")
    p = load(profile_file, real_home)
    sandbox = tempfile.mkdtemp(prefix="agent-harness-roundtrip-")
    try:
        home = os.path.join(sandbox, "home")
        os.makedirs(home)
        zip_path = os.path.join(sandbox, "export.zip")
        out, plan = transfer.export(profile_file, real_home, zip_path, lean=True)
        print(f"exported {os.path.getsize(out) / 1e6:.1f} MB; links left out: {len(plan.skipped_links)}")
        with zipfile.ZipFile(out) as zf:
            zf.extract("bootstrap.sh", sandbox)
        env = {**os.environ, "HOME": home, "AGENT_HARNESS_REPO": ROOT, "AGENT_HARNESS_DIR": os.path.join(home, ".local", "share", "agent-harness")}
        proc = subprocess.run(["sh", os.path.join(sandbox, "bootstrap.sh"), out], env=env, capture_output=True, text=True)
        lines = proc.stdout.splitlines()
        print("\n".join(ln for ln in lines if ln.startswith(("FAIL", "WARN", "SKIP", "All checks", "check(s)")) or "check(s) failed" in ln))
        if proc.returncode not in (0, 1):
            print(proc.stderr, file=sys.stderr)
            return 2

        notes = p.projects_dir
        real = snapshot(real_home, p.base, p.backup.lean_exclude, notes)
        sand_profile = os.path.join(home, os.path.relpath(p.base, real_home))
        sand = snapshot(home, sand_profile, p.backup.lean_exclude, os.path.join(home, os.path.relpath(notes, real_home)))
        print(f"hub entries: real {len(real[1])}, sandbox {len(sand[1])}; external links not compared: {sorted(real[2])}")
        problems = diff("links", real[0], sand[0]) + diff("content", real[1], sand[1])
        print("harness link maps (informational):")
        harness = diff("harness", harness_links(real_home), harness_links(home))
        print(f"hub parity: {problems} difference(s); harness link differences: {harness}")
        return 1 if problems else 0
    finally:
        if args.keep:
            print(f"sandbox kept at {sandbox}")
        else:
            shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
