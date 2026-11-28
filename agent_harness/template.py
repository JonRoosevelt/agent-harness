import json
import os

from . import answers as ans
from . import plugins

COMMENTS = {
    "harnesses": "Harnesses to wire: claude, cursor, cursor-t3 (Cursor inside T3 Code), codex, antigravity, t3. Prefilled with what was found here.",
    "language.reply": '"mirror" = reply in the language of each of your messages; "fixed" = always reply_language.',
    "language.reply_language": 'Only read when reply is "fixed", for example "English".',
    "language.artifacts": "Language of text other people read: code, commits, PRs, tickets, docs.",
    "voice.style": "plain | caveman-lite | caveman-full | caveman-ultra | custom.",
    "voice.custom": 'Only read when style is "custom": the voice in a sentence or two.',
    "voice.headings": "avoid | allow: headings in short answers.",
    "voice.tables": "avoid | allow.",
    "voice.closing_questions": 'true allows closing offers and questions ("Want me to...?").',
    "voice.report": "End multi-step runs with a short report.",
    "voice.report_headings": "Headings of that report; read only when report is true.",
    "engineering.simplest": "true = simplest-solution mode (the ponytail rule: least code that works).",
    "engineering.comments": 'why-only = only a non-obvious why, no narration; normal = no rule.',
    "engineering.commit_policy": 'ask = always ask first | workflows = autonomous only inside commit_workflows | autonomous = when checks pass.',
    "engineering.commit_workflows": 'Skill or job names; read only when commit_policy is "workflows".',
    "rules.entries": "null derives caveman from a caveman voice and ponytail from simplest. Or a list: public names (caveman, ponytail), owner/repo/path/to/file.mdc, or local files.",
    "skills.entries": 'Skills to include: "owner/repo", "owner/repo/path", a git URL, a local folder, or {"spec": "owner/repo", "pick": ["name"]}.',
    "skills.bundled": "Maintenance skills shipped with the tool: harness-check, harness-migrate.",
    "plugins.marketplaces": 'Claude Code marketplaces: [{"name": "market", "source": "owner/repo"}]. Prefilled from your Claude settings.',
    "plugins.entries": 'Claude Code plugins: [{"name": "plugin@market", "enabled": true}]. Prefilled from your Claude settings.',
    "projects.code_roots": "Folders holding your git checkouts (finds team skills; .artifacts links go into them).",
    "projects.artifacts_exclude": "Repos that must NOT get a .artifacts folder.",
    "projects.memory_dir": "Agent memory: a folder inside the profile, or a path.",
    "projects.projects_dir": "Folder inside the profile for per-repo notes.",
    "integrations.instructions_hook": "Cursor session hook that injects AGENTS.md and links .artifacts.",
    "integrations.rtk": "Cursor hook for rtk. Prefilled with whether rtk is on PATH.",
    "integrations.code_review_graph": "Cursor hook for code-review-graph. Prefilled with whether it is on PATH.",
    "bot.enabled": "true if you run a bot with its own profile folder.",
    "bot.dir": 'Path to the bot\'s profile folder; required when enabled is true.',
    "bot.name": "What you call the bot.",
    "bot.exceptions": "Exceptions that apply in bot jobs: " + ", ".join(ans.BOT_EXCEPTIONS) + ".",
    "backup.export_dir": "Folder for export zips.",
    "backup.with_secrets": "Include secrets (encrypted with a passphrase) in exports by default.",
    "backup.secrets": "Extra secret files to include when exporting.",
    "instructions_file": "A hand-written AGENTS.md to copy in instead of generating one; empty generates it.",
    "profile_extra": "Keys merged last into profile.json for what no question covers (see docs/setup.md).",
}
CODE_ROOT_CANDIDATES = ("~/code", "~/Code", "~/dev", "~/Dev", "~/src", "~/projects", "~/Projects", "~/workspace")


def strip_comments(text):
    out, i, in_str = [], 0, False
    while i < len(text):
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(text[i + 1:i + 2])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def detected_defaults(home, which):
    a = ans.defaults(home, which)
    a["projects"]["code_roots"] = [r for r in CODE_ROOT_CANDIDATES if os.path.isdir(os.path.join(home, r[2:]))][:1]
    markets, entries = plugins.from_settings(home)
    a["plugins"]["marketplaces"], a["plugins"]["entries"] = markets, [e for e in entries if e["enabled"]]
    return a


def _field(key, comment_key, value, pad):
    return f"{pad}// {COMMENTS[comment_key]}\n{pad}{json.dumps(key)}: {json.dumps(value)}"


def render(home, which):
    parts = []
    for key, value in detected_defaults(home, which).items():
        if isinstance(value, dict) and key != "profile_extra":
            inner = ",\n".join(_field(f, f"{key}.{f}", v, "    ") for f, v in value.items())
            parts.append(f"  {json.dumps(key)}: {{\n{inner}\n  }}")
        else:
            parts.append(_field(key, key, value, "  "))
    return "{\n" + ",\n".join(parts) + "\n}\n"
