import os


def apply(p, env):
    if p.instructions:
        env.lk.link(p.instructions, os.path.join(env.home, ".codex", "AGENTS.md"))


def manual_steps(p, env):
    return ["Codex: sign in again (codex login)."]
