import json
import os
import shlex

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
