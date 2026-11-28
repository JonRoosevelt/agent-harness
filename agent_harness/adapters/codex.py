import os


def apply(p, env):
    if p.instructions:
        env.lk.link(p.instructions, os.path.join(env.home, ".codex", "AGENTS.md"))
