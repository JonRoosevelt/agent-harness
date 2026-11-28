import os

from ..repos import git, git_checkouts, repo_name, worktrees

LINK_NAME = ".artifacts"


def _drop_legacy_claude_links(lk, top, notes):
    folder = os.path.join(top, ".claude")
    if not os.path.isdir(folder):
        return
    for item in sorted(os.listdir(folder)):
        path = os.path.join(folder, item)
        if not os.path.islink(path):
            continue
        target = os.path.normpath(os.path.join(folder, os.readlink(path)))
        if target == notes or target.startswith(notes + os.sep):
            lk.remove_link(path, "old notes link")


def expose(p, env, top):
    """Links the project notes into one checkout or worktree as .artifacts and keeps git from seeing them."""
    repo = repo_name(top)
    if not repo or repo in p.artifacts_exclude or not os.path.isdir(os.path.join(p.projects_dir, repo)):
        return
    lk = env.lk
    notes = os.path.join(env.hub, "projects", repo)
    lk.link(notes, os.path.join(top, LINK_NAME))
    common = git(top, "rev-parse", "--git-common-dir") or ".git"
    common = common if os.path.isabs(common) else os.path.join(top, common)
    lk.ensure_line(os.path.join(common, "info", "exclude"), "/" + LINK_NAME)
    _drop_legacy_claude_links(lk, top, notes)


def apply(p, env):
    if not (p.projects_dir and p.code_roots):
        return
    for main in git_checkouts(p.code_roots):
        listed = worktrees(main)
        if listed is None:
            env.lk.record("skip", main, "git worktree list failed")
            continue
        # git reports resolved paths; keep the path the user configured for the main checkout.
        others = [w for w in listed if os.path.realpath(w) != os.path.realpath(main)]
        for checkout in [main, *others]:
            if os.path.isdir(checkout):
                expose(p, env, checkout)


def refresh(p, env, paths):
    """Session-start refresh: with paths, expose just those checkouts; without, everything apply would."""
    if not p.projects_dir:
        return
    if not paths:
        apply(p, env)
        return
    for path in paths:
        top = git(path, "rev-parse", "--show-toplevel")
        if top:
            expose(p, env, top)
