import copy
import os
import shutil

SECTIONS = ("harnesses", "language", "voice", "engineering", "rules", "skills", "plugins", "projects", "integrations", "bot", "backup")
TOP_KEYS = set(SECTIONS) | {"instructions_file", "profile_extra"}

HARNESS_IDS = {
    "claude": "Claude Code",
    "cursor": "Cursor (app and CLI)",
    "cursor-t3": "Cursor inside T3 Code",
    "codex": "Codex",
    "antigravity": "Antigravity",
    "t3": "T3 Code",
}
ADAPTER_OF = {"claude": "claude", "cursor": "cursor", "cursor-t3": "cursor", "codex": "codex", "antigravity": "antigravity"}
ADAPTER_ORDER = ("claude", "cursor", "codex", "antigravity")

VOICE_STYLES = ("plain", "caveman-lite", "caveman-full", "caveman-ultra", "custom")
COMMIT_POLICIES = ("ask", "workflows", "autonomous")
COMMENT_POLICIES = ("why-only", "normal")
BOT_EXCEPTIONS = {
    "chat_prose": "Chat replies: short, readable by non-engineers, normal prose (no terse style, no end-of-run headings).",
    "draft_prs": "Pull requests open as drafts.",
    "ticket_only": "Write to the issue tracker and docs only for the ticket the bot is working on.",
    "no_merge": "Never approve or merge without the owner's go-ahead in the thread.",
    "no_direct_post": "Never post to chat directly; the reply is posted for you.",
    "question_tool": "Ask questions through the chat question tool instead of a wizard.",
    "memory_proposals": "\"Remember this\" and corrections become a knowledge proposal as the bot's brief says, not a write to ~/.agents/memory/.",
}
INTEGRATION_BINARIES = {"rtk": "rtk", "code_review_graph": "code-review-graph"}
DEFAULT_REPORT = ["Summary", "Changes", "Open questions"]


class AnswersError(Exception):
    pass


def detect_harnesses(home, which=shutil.which):
    def has(*dirs, bins=()):
        return any(os.path.isdir(os.path.join(home, d)) for d in dirs) or any(which(b) for b in bins)

    found = {
        "claude": has(".claude", bins=("claude",)),
        "cursor": has(".cursor", bins=("cursor", "cursor-agent")) or os.path.isdir("/Applications/Cursor.app"),
        "codex": has(".codex", bins=("codex",)),
        "antigravity": has(".gemini", bins=("antigravity",)),
        "t3": has(".t3"),
    }
    found["cursor-t3"] = found["cursor"] and found["t3"]
    return [h for h in HARNESS_IDS if found[h]]


def detect_binaries(which=shutil.which):
    return {key: bool(which(binary)) for key, binary in INTEGRATION_BINARIES.items()}


def defaults(home, which=shutil.which, detected=None):
    detected = detect_harnesses(home, which) if detected is None else detected
    bins = detect_binaries(which)
    return {
        "harnesses": detected or ["claude"],
        "language": {"reply": "mirror", "reply_language": "", "artifacts": "English"},
        "voice": {
            "style": "plain", "custom": "", "headings": "avoid", "tables": "avoid",
            "closing_questions": False, "report": True, "report_headings": list(DEFAULT_REPORT),
        },
        "engineering": {"simplest": False, "comments": "why-only", "commit_policy": "ask", "commit_workflows": []},
        "rules": {"entries": None},
        "skills": {"entries": [], "bundled": ["harness-check", "harness-migrate"]},
        "plugins": {"marketplaces": [], "entries": []},
        "projects": {"code_roots": [], "artifacts_exclude": [], "memory_dir": "memory", "projects_dir": "projects"},
        "integrations": {"instructions_hook": True, "rtk": bins["rtk"], "code_review_graph": bins["code_review_graph"]},
        "bot": {"enabled": False, "dir": "", "name": "the bot", "exceptions": list(BOT_EXCEPTIONS)},
        "backup": {"export_dir": "~/Desktop", "with_secrets": False, "secrets": []},
        "instructions_file": "",
        "profile_extra": {},
    }


def derived_rules(a):
    out = []
    if a["voice"]["style"].startswith("caveman"):
        out.append("caveman")
    if a["engineering"]["simplest"]:
        out.append("ponytail")
    return out


def rule_entries(a):
    entries = a["rules"]["entries"]
    return derived_rules(a) if entries is None else entries


def merge(base, extra):
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _check_keys(data, allowed, where):
    unknown = set(data) - set(allowed)
    if unknown:
        raise AnswersError(f"{where}: unknown keys {sorted(unknown)}")


def _enum(value, options, where):
    if value not in options:
        raise AnswersError(f"{where}: expected one of {list(options)}, got {value!r}")


def _list(value, where):
    if not isinstance(value, list):
        raise AnswersError(f"{where}: expected a list")


def validate(a):
    _check_keys(a, TOP_KEYS, "answers")
    for h in a["harnesses"]:
        _enum(h, HARNESS_IDS, "harnesses")
    _enum(a["language"]["reply"], ("mirror", "fixed"), "language.reply")
    if a["language"]["reply"] == "fixed" and not a["language"]["reply_language"]:
        raise AnswersError("language.reply_language: required when reply is fixed")
    _enum(a["voice"]["style"], VOICE_STYLES, "voice.style")
    if a["voice"]["style"] == "custom" and not a["voice"]["custom"].strip():
        raise AnswersError("voice.custom: required when style is custom")
    _enum(a["voice"]["headings"], ("avoid", "allow"), "voice.headings")
    _enum(a["voice"]["tables"], ("avoid", "allow"), "voice.tables")
    _list(a["voice"]["report_headings"], "voice.report_headings")
    _enum(a["engineering"]["comments"], COMMENT_POLICIES, "engineering.comments")
    _enum(a["engineering"]["commit_policy"], COMMIT_POLICIES, "engineering.commit_policy")
    for key in DEFAULTS_SHAPE:
        _check_keys(a[key], DEFAULTS_SHAPE[key], key)
    for ex in a["bot"]["exceptions"]:
        _enum(ex, BOT_EXCEPTIONS, "bot.exceptions")
    if a["bot"]["enabled"] and not a["bot"]["dir"]:
        raise AnswersError("bot.dir: required when the bot is enabled")
    if a["rules"]["entries"] is not None:
        _list(a["rules"]["entries"], "rules.entries")
    _list(a["skills"]["entries"], "skills.entries")
    _list(a["skills"]["bundled"], "skills.bundled")
    _list(a["plugins"]["marketplaces"], "plugins.marketplaces")
    _list(a["plugins"]["entries"], "plugins.entries")
    if not isinstance(a["profile_extra"], dict):
        raise AnswersError("profile_extra: expected an object")
    return a


DEFAULTS_SHAPE = {k: v for k, v in defaults("/nonexistent", which=lambda b: None, detected=[]).items() if isinstance(v, dict) and k != "profile_extra"}


def resolve(home, provided, which=shutil.which, detected=None):
    provided = provided or {}
    _check_keys(provided, TOP_KEYS, "answers")
    for key in SECTIONS:
        if key in provided and not isinstance(provided[key], dict) and key != "harnesses":
            raise AnswersError(f"{key}: expected an object")
    merged = merge(defaults(home, which, detected), provided)
    return validate(merged)


def adapters(a):
    chosen = {ADAPTER_OF[h] for h in a["harnesses"] if h in ADAPTER_OF}
    return [h for h in ADAPTER_ORDER if h in chosen]


def uses_t3(a):
    return "cursor-t3" in a["harnesses"] or "t3" in a["harnesses"]
