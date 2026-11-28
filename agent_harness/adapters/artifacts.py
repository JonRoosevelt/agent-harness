import os
import subprocess

from .claude import checkouts

LINK_NAME = ".artifacts"


def _git(path, *args):
    try:
        out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def _worktrees(main):
    out = _git(main, "worktree", "list", "--porcelain")
    if out is None:
        return None
    return [line[len("worktree "):] for line in out.splitlines() if line.startswith("worktree ")]


def apply(p, env):
    if not (p.projects_dir and p.code_roots):
        return
    lk = env.lk
    for main in checkouts(p.code_roots):
        if not os.path.exists(os.path.join(main, ".git")):
            continue
        remote = _git(main, "remote", "get-url", "origin") or ""
        repo = os.path.basename(remote.rstrip("/")).removesuffix(".git")
        if not repo or repo in p.artifacts_exclude or not os.path.isdir(os.path.join(p.projects_dir, repo)):
            continue
        listed = _worktrees(main)
        if listed is None:
            lk.record("skip", main, "git worktree list failed")
            continue
        # git reports resolved paths; keep the path the user configured for the main checkout.
        others = [w for w in listed if os.path.realpath(w) != os.path.realpath(main)]
        notes = os.path.join(env.hub, "projects", repo)
        for checkout in [main, *others]:
            if os.path.isdir(checkout):
                lk.link(notes, os.path.join(checkout, LINK_NAME))

        common = _git(main, "rev-parse", "--git-common-dir") or ".git"
        common = common if os.path.isabs(common) else os.path.join(main, common)
        lk.ensure_line(os.path.join(common, "info", "exclude"), "/" + LINK_NAME)

