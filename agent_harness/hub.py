import os


def _dir_link(lk, src, dest):
    if not src:
        return
    if os.path.abspath(src) == os.path.abspath(dest):
        lk.mkdir(dest)
        return
    lk.remove_empty_dir(dest)
    lk.link(src, dest)


def apply(p, env):
    lk, hub = env.lk, env.hub
    lk.mkdir(hub)
    if p.instructions:
        lk.link(p.instructions, os.path.join(hub, "AGENTS.md"))

    if p.rules_dir:
        lk.link(p.rules_dir, os.path.join(hub, "rules"))
    elif p.rules:
        lk.mkdir(os.path.join(hub, "rules"))
        for f in p.rules:
            lk.link(f, os.path.join(hub, "rules", os.path.basename(f)))

    if p.scripts_dir:
        lk.link(p.scripts_dir, os.path.join(hub, "scripts"))

    lk.mkdir(os.path.join(hub, "skills"))
    for s in p.skills:
        dest = s.hub_dest(hub)
        if s.path and os.path.abspath(s.path) != os.path.abspath(dest):
            lk.link(s.path, dest)

    _dir_link(lk, p.memory_dir, os.path.join(hub, "memory"))
    if p.projects_dir:
        lk.mkdir(p.projects_dir)
    _dir_link(lk, p.projects_dir, os.path.join(hub, "projects"))
