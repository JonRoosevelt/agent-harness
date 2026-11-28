import json
import os

from .. import hooks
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

    if p.projects_dir and p.code_roots:
        ensure_session_hook(p, env)

    if p.instructions:
        lk.ensure_line(os.path.join(claude, "CLAUDE.md"), IMPORT_LINE, prepend=True)
    if p.commands_dir:
        lk.link(p.commands_dir, os.path.join(claude, "commands"))
    if p.agents_dir:
        lk.link(p.agents_dir, os.path.join(claude, "agents"))


REFRESH_MARKERS = ("refresh --profile", "link-project-notes")


def _has_refresh(settings):
    for entry in settings.get("hooks", {}).get("SessionStart", []):
        for hook in entry.get("hooks", []):
            if any(m in hook.get("command", "") for m in REFRESH_MARKERS):
                return True
    return False


def ensure_session_hook(p, env):
    """Adds the SessionStart hook that links .artifacts into the session's checkout; no other key is touched."""
    lk = env.lk
    path = os.path.join(env.home, ".claude", "settings.json")
    settings = {}
    if os.path.exists(path):
        try:
            with open(path) as f:
                settings = json.load(f)
        except (OSError, json.JSONDecodeError):
            lk.record("skip", path, "not valid JSON, session hook not added")
            return
        if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
            lk.record("skip", path, "unexpected shape, session hook not added")
            return
    if _has_refresh(settings):
        lk.record("ok", path)
        return
    command = hooks.refresh_command(p.file) + ' "${CLAUDE_PROJECT_DIR:-$PWD}" >/dev/null 2>&1 || true'
    entry = {"matcher": "", "hooks": [{"type": "command", "command": command, "timeout": 10}]}
    lk.record("update" if settings else "new", path, "SessionStart hook: link project notes")
    if lk.dry_run:
        return
    settings.setdefault("hooks", {}).setdefault("SessionStart", []).append(entry)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".agent-harness-tmp", "w") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")
    os.replace(path + ".agent-harness-tmp", path)


def manual_steps(p, env):
    return ["Claude Code: sign in again (claude)."]
