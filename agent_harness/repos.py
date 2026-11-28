import os
import re
import subprocess


def git(path, *args):
    try:
        out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def checkouts(code_roots):
    for root in code_roots:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            path = os.path.join(root, name)
            if os.path.isdir(path) and not os.path.islink(path):
                yield path


def repo_name(path):
    remote = git(path, "remote", "get-url", "origin") or ""
    return os.path.basename(remote.rstrip("/")).removesuffix(".git")


def worktrees(main):
    out = git(main, "worktree", "list", "--porcelain")
    if out is None:
        return None
    return [line[len("worktree "):] for line in out.splitlines() if line.startswith("worktree ")]


def memory_key(checkout):
    return re.sub(r"[/.]", "-", checkout)


def git_checkouts(code_roots):
    return [c for c in checkouts(code_roots) if os.path.exists(os.path.join(c, ".git"))]
