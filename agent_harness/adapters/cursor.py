import os

from .. import hooks


def _install_hooks(p, env, cursor):
    lk = env.lk
    scripts = hooks.scripts(p.cursor_hooks, p.file)
    if scripts:
        lk.replace_link_with_dir(os.path.join(cursor, "hooks"))
        for name, text in scripts.items():
            lk.write_file(os.path.join(cursor, "hooks", name), text, 0o755)
    lk.write_file(os.path.join(cursor, "hooks.json"), hooks.render(p.cursor_hooks))


def apply(p, env):
    lk = env.lk
    cursor = os.path.join(env.home, ".cursor")

    if p.commands_dir:
        lk.link(p.commands_dir, os.path.join(cursor, "commands"))
    if p.agents_dir:
        lk.link(p.agents_dir, os.path.join(cursor, "agents"))
    if p.cursor_hooks is not None:
        _install_hooks(p, env, cursor)

    rules_src = env.rules_source(p)
    if p.rules_dir or p.rules:
        lk.remove_empty_dir(os.path.join(cursor, "rules"))
        lk.link(rules_src, os.path.join(cursor, "rules"))


def manual_steps(p, env):
    steps = ["Cursor: sign in again (cursor-agent login)."]
    if p.cursor_user_rules and os.path.isfile(p.cursor_user_rules):
        with open(p.cursor_user_rules) as f:
            text = f.read().strip()
        steps.append("Cursor: Settings > Rules > User Rules, paste this text:\n\n" + _indent(text))
    return steps


def _indent(text):
    return "\n".join("    " + line for line in text.splitlines())
