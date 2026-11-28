import os

from ..repos import checkouts, memory_key

IMPORT_LINE = "@~/.agents/AGENTS.md"


def apply(p, env):
    lk = env.lk
    claude = os.path.join(env.home, ".claude")

    for s in p.skills:
        lk.link(s.source(env.hub), os.path.join(claude, "skills", s.name))

    if p.memory_dir:
        for checkout in checkouts(p.code_roots):
            name = os.path.basename(checkout)
            if not os.path.isdir(os.path.join(p.memory_dir, name)):
                continue
            dest = os.path.join(claude, "projects", memory_key(checkout), "memory")
            lk.link(os.path.join(env.hub, "memory", name), dest)

    if p.instructions:
        lk.ensure_line(os.path.join(claude, "CLAUDE.md"), IMPORT_LINE, prepend=True)
    if p.commands_dir:
        lk.link(p.commands_dir, os.path.join(claude, "commands"))
    if p.agents_dir:
        lk.link(p.agents_dir, os.path.join(claude, "agents"))


def manual_steps(p, env):
    return ["Claude Code: sign in again (claude)."]
