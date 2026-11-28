import os

from .files import render_file


def apply(p, env):
    if p.instructions:
        env.lk.link(p.instructions, os.path.join(env.home, ".codex", "AGENTS.md"))
    if p.codex_config:
        render_file(env, p.codex_config, os.path.join(env.home, ".codex", "config.toml"), 0o600)


def manual_steps(p, env):
    return ["Codex: sign in again (codex login)."]
