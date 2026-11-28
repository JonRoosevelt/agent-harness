import os


def apply(p, env):
    lk = env.lk
    cursor = os.path.join(env.home, ".cursor")

    if p.commands_dir:
        lk.link(p.commands_dir, os.path.join(cursor, "commands"))
    if p.agents_dir:
        lk.link(p.agents_dir, os.path.join(cursor, "agents"))
    if p.cursor_hooks_dir:
        lk.link(p.cursor_hooks_dir, os.path.join(cursor, "hooks"))
    if p.cursor_hooks_config:
        lk.link(p.cursor_hooks_config, os.path.join(cursor, "hooks.json"))

    rules_src = env.rules_source(p)
    if p.rules_dir or p.rules:
        lk.remove_empty_dir(os.path.join(cursor, "rules"))
        lk.link(rules_src, os.path.join(cursor, "rules"))
