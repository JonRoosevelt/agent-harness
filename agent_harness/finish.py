import re
import os

from . import check as check_mod
from . import hooks, plugins
from .apply import ADAPTERS, run
from .env import Env
from .profile import ProfileError, load


def short(text, home):
    if not home:
        return text
    # Only a home at the start of a path, so /private/var/... is not mangled when HOME is /var/...
    return re.sub(r"(?<![\w/.~-])" + re.escape(home.rstrip("/")) + r"(?=/|\s|$)", "~", text)


def print_apply(lk, home, dry_run, verbose):
    for a in lk.actions:
        if a.status == "ok" and not verbose:
            continue
        print(f"{a.status:<8}{short(a.dest, home)} {short(a.detail, home)}".rstrip())
    counts = ", ".join(f"{n} {s}" for s, n in sorted(lk.summary().items())) or "nothing to do"
    print(("dry run, nothing written: " if dry_run else "") + counts)


def print_check(results, home):
    for r in results:
        print(short(check_mod.format_result(r), home))
    fails = check_mod.failed(results)
    print()
    print("All checks passed." if not fails else f"{fails} check(s) failed.")
    return fails


def plugin_plan(p):
    if p.claude_plugins is None or "claude" not in p.harnesses:
        return None
    pl = plugins.plan(p.claude_plugins)
    return None if pl.empty and not pl.unknown else pl


def plugin_steps(pl):
    steps = []
    if pl.cli is False:
        steps.append("Claude Code plugins: install the claude CLI first.")
    if plugins.lines(pl):
        steps.append("Claude Code plugins, run (or `agent-harness apply --install-plugins`):\n\n" + "\n".join("    " + ln for ln in plugins.lines(pl)))
    for market in pl.unknown:
        steps.append(f"Claude Code plugins: marketplace {market} is not in profile.json claude.plugins.marketplaces; add its source there.")
    return steps


def manual_steps(p, env):
    steps = []
    for name in p.harnesses:
        steps += ADAPTERS[name].manual_steps(p, env)
    pl = plugin_plan(p)
    if pl:
        steps += plugin_steps(pl)
    if p.cursor_hooks is not None and "cursor" in p.harnesses:
        for name, where in hooks.missing(p.cursor_hooks, env.home):
            steps.append(f"Cursor hook command {name} not found ({where}): {hooks.hint(name, p.install_hints)}.")
    if p.code_roots:
        roots = ", ".join(short(r, env.home) for r in p.code_roots)
        steps.append(f"Clone your repos under {roots}, then rerun `agent-harness apply`: it links .artifacts and Claude's project memory per repo.")
    if p.bot:
        steps.append(f"Reinstall the bot app; its profile folder is {short(p.bot.dir, env.home)}. Without --with-secrets, redo its tokens.")
    steps.append("Skills with their own dependencies (node_modules) need their install step rerun.")
    return steps


def apply_check_report(profile_file, home, apply=True, fetcher=None):
    try:
        p = load(profile_file, home)
        lk = run(profile_file, home, fetcher=fetcher) if apply else None
    except ProfileError as e:
        print(f"profile error: {e}")
        return 2
    if lk:
        print()
        print_apply(lk, home, False, False)
    print()
    if apply:
        fails = print_check(check_mod.run(profile_file, home), home)
    else:
        fails = 0
        print("Not applied (--no-apply). Run `agent-harness apply`, then `agent-harness check`.")
    print("\nManual steps left:")
    for i, step in enumerate(manual_steps(p, Env(home, lk)), 1):
        print(f"{i}. {step}")
    return 1 if fails or (lk and lk.failed) else 0


def profile_file_of(path):
    path = os.path.expanduser(path)
    return os.path.join(path, "profile.json") if os.path.isdir(path) else path
