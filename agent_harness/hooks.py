import json
import os
import shlex
import shutil

from . import tool

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cursor")
SCRIPTS = {
    "instructions": ("shared-instructions.sh",),
    "rtk": ("rtk-rewrite.sh",),
    "code_review_graph": ("code-review-graph.sh",),
}

BUILTIN = {
    "instructions": [("sessionStart", {"command": "./hooks/shared-instructions.sh", "timeout": 10})],
    "rtk": [("preToolUse", {"command": "./hooks/rtk-rewrite.sh", "matcher": "Shell"})],
    "code_review_graph": [
        ("afterFileEdit", {"command": "./hooks/code-review-graph.sh update", "matcher": "Write", "timeout": 30}),
        ("sessionStart", {"command": "./hooks/code-review-graph.sh status", "timeout": 10}),
    ],
}
# Per event, built-ins keep this order after any "first" extras and before the "last" ones.
BUILTIN_ORDER = ("code_review_graph", "rtk", "instructions")


def generate(cfg):
    events = {}

    def add(event, entry, bucket):
        events.setdefault(event, {"first": [], "builtin": [], "last": []})[bucket].append(entry)

    for raw in cfg.extra:
        entry = {k: v for k, v in raw.items() if k not in ("event", "position")}
        add(raw["event"], entry, raw.get("position", "last"))
    for name in BUILTIN_ORDER:
        if getattr(cfg, name):
            for event, entry in BUILTIN[name]:
                add(event, dict(entry), "builtin")
    hooks = {e: b["first"] + b["builtin"] + b["last"] for e, b in sorted(events.items())}
    return {"hooks": hooks, "version": 1}


def render(cfg):
    return json.dumps(generate(cfg), indent=2) + "\n"


def refresh_command(profile_file):
    return f"{tool.command()} refresh --profile {shlex.quote(profile_file)}"


def scripts(cfg, profile_file):
    out = {}
    for name, files in SCRIPTS.items():
        if not getattr(cfg, name):
            continue
        for fname in files:
            with open(os.path.join(DATA, fname)) as f:
                text = f.read()
            out[fname] = text.replace("@@REFRESH@@", refresh_command(profile_file))
    return out


NEEDS = {"instructions": ("jq",), "rtk": ("rtk", "jq"), "code_review_graph": ("code-review-graph", "jq")}
INTERPRETERS = {"sh", "bash", "zsh", "python", "python3", "node"}
SEARCH_DIRS = ("/opt/homebrew/bin", "~/.local/bin")  # the dirs the generated scripts add to PATH
GENERIC_HINT = "install it, or remove the hook from the profile"


def _found(name, home):
    if "/" in name:
        path = home + name[1:] if name.startswith("~/") else name
        return os.path.isfile(path) and os.access(path, os.X_OK)
    extra = [home + d[1:] if d.startswith("~") else d for d in SEARCH_DIRS]
    return bool(shutil.which(name, path=os.pathsep.join([os.environ.get("PATH", ""), *extra])))


def _command_needs(command):
    try:
        tokens = shlex.split(command)
    except ValueError:
        return []
    if not tokens or tokens[0].startswith("."):
        return []
    needs = [tokens[0]]
    if os.path.basename(tokens[0]) in INTERPRETERS and len(tokens) > 1 and not tokens[1].startswith("-"):
        needs.append(tokens[1])
    return needs


def missing(cfg, home):
    """(name, where) for each executable the generated hooks call that is not installed; a script argument must only exist."""
    seen, out = set(), []

    def need(name, where, script=False):
        key = os.path.basename(name)
        ok = _found(name, home) if not script else os.path.exists(home + name[1:] if name.startswith("~/") else name)
        if key not in seen and not ok:
            seen.add(key)
            out.append((key, where))

    for name in BUILTIN_ORDER:
        if getattr(cfg, name):
            for binary in NEEDS[name]:
                need(binary, f"built-in {name.replace('_', '-')} hook")
    for raw in cfg.extra:
        names = _command_needs(raw["command"])
        for i, name in enumerate(names):
            need(name, f"cursor_hooks.extra {raw['event']}", script=i > 0)
    return out


def hint(name, hints):
    return hints.get(name) or GENERIC_HINT
