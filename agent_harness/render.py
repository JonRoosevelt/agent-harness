import re

from . import answers as ans

FRONTMATTER = "---\ndescription: Personal instructions shared by every harness, provider and model\nalwaysApply: true\n---\n"
FOOTER = "<!-- Text outside the agent-harness markers is yours and is never rewritten. -->\n"
MARKER = re.compile(r"<!-- agent-harness:begin ([\w-]+) -->")
BLOCK_ORDER = ("language", "voice", "harnesses", "rules", "engineering", "projects", "bot")
SECTION_BLOCKS = {
    "harnesses": ("harnesses",), "language": ("language",), "voice": ("voice",), "engineering": ("engineering",),
    "rules": ("rules",), "projects": ("projects",), "bot": ("bot",),
}


def begin(name):
    return f"<!-- agent-harness:begin {name} -->"


def end(name):
    return f"<!-- agent-harness:end {name} -->"


def wrap(name, body):
    return f"{begin(name)}\n{body.strip()}\n{end(name)}"


def replace_block(text, name, body):
    # A file with no markers at all is hand-written and is never touched.
    rx = re.compile(re.escape(begin(name)) + r".*?" + re.escape(end(name)), re.S)
    if rx.search(text):
        if body.strip():
            return rx.sub(lambda _m: wrap(name, body), text, count=1), "replaced"
        return re.sub(r"\n{3,}", "\n\n", rx.sub("", text, count=1)), "replaced"
    if body.strip() and MARKER.search(text):
        return text.rstrip("\n") + "\n\n" + wrap(name, body) + "\n", "added"
    return text, "untouched"


def has_markers(text):
    return bool(MARKER.search(text))


def _names(a):
    return ", ".join(ans.HARNESS_IDS[h] for h in a["harnesses"] if h != "t3") or "your coding agents"


def language(a, **_):
    lang = a["language"]
    first = ("Reply in the language of the user's latest message." if lang["reply"] == "mirror"
             else f"Always reply in {lang['reply_language']}, whatever language the message uses.")
    return (f"## Language\n{first}\nText other people read (code, comments, commits, pull requests, tickets, docs, "
            f"messages to teammates, briefs for other agents) is always in {lang['artifacts']}.")


def _style_text(v):
    style = v["style"]
    if style == "plain":
        return "Reply plainly and concisely: lead with the result, keep every technical detail, skip filler."
    if style == "custom":
        return v["custom"].strip()
    level = style.split("-")[1]
    return (f"Reply in caveman {level} (`~/.agents/rules/caveman.mdc`): terse fragments, all technical substance kept, no filler. "
            "Caveman steps aside for security warnings, irreversible actions and when the user is confused. "
            "Text other people read is never caveman.")


def voice(a, **_):
    v = a["voice"]
    lines = [
        "## Voice",
        _style_text(v),
        "- Headings: none in short answers." if v["headings"] == "avoid" else "- Headings are fine when they help.",
        "- Tables only for data that is really tabular." if v["tables"] == "avoid" else "- Tables are fine.",
        "- Open with what you did or found. Don't end with offers or open questions (\"Want me to...?\") unless you are blocked; recommend, then continue."
        if not v["closing_questions"] else "- Open with what you did or found. A closing question or offer is fine when it moves the work on.",
    ]
    if v["report"] and v["report_headings"]:
        heads = ", ".join(f"**{h}**" for h in v["report_headings"])
        lines.append(f"\nEnd every multi-step run (not quick Q&A) with these headings: {heads}. "
                     "Leave a heading's body as \"none\" rather than dropping it.")
    return "\n".join(lines)


def harnesses(a, profile_label="~/.agent-profile", **_):
    text = (f"## Where instructions come from\nThese rules hold for {_names(a)}, whatever the provider or model.\n\n"
            "Order when two sources disagree:\n"
            "1. The harness's own safety limits.\n"
            "2. The repository's own versioned instructions (`AGENTS.md`, `CLAUDE.md`, `.cursor/rules`, `.agents/skills`) "
            "for that repository's code conventions. Never ignore them.\n"
            "3. `~/.agents/`: this file, `~/.agents/rules/`, `~/.agents/memory/`, `~/.agents/skills/` and the project artifacts. "
            "It wins over `~/.claude`, `~/.cursor` and any personal file left inside a checkout.\n\n"
            f"Personal rules live only in `{profile_label}` (unversioned; `agent-harness export` backs it up). `~/.agents` is generated "
            "from it: edit the profile, relink with `agent-harness apply`, verify with `agent-harness check`.")
    if ans.uses_t3(a):
        text += ("\n\nCursor inside T3 Code reads this file only because the account User Rules tell it to "
                 "(`cursor/user-rules.txt` in the profile); keep the two in sync.")
    return text


def rules(a, rule_files=(), **_):
    listing = f" ({', '.join(rule_files)})" if rule_files else ""
    return (f"## Rules\nAt session start, read every file in `~/.agents/rules/`{listing} if your harness didn't load them.")


def engineering(a, **_):
    e = a["engineering"]
    lines = ["## Code"]
    if e["simplest"]:
        lines.append("- Follow `~/.agents/rules/ponytail.mdc`: the simplest solution that works, after understanding the problem.")
    if e["comments"] == "why-only":
        lines.append("- Comments only record a non-obvious why (hidden constraint, workaround, subtle invariant). No narrative or decorative "
                     "comments, no file-header blocks, no docstrings restating what a function does; that belongs in the commit or PR description.")
    policy = e["commit_policy"]
    if policy == "ask" or (policy == "workflows" and not e["commit_workflows"]):
        lines.append("- Never commit or push unless asked. Present the work and wait.")
    elif policy == "workflows":
        names = ", ".join(f"`{w}`" for w in e["commit_workflows"])
        lines.append(f"- Commit and push without asking only inside these workflows: {names}, or when asked. Otherwise present the work and wait.")
    else:
        lines.append("- Commit and push when the work is done and its checks pass. Never force-push without asking.")
    return "\n".join(lines)


def projects(a, **_):
    return ("## Project artifacts and memory\n"
            "Unversioned work notes for a repo live in `~/.agents/projects/<repo>/`, seen from every checkout and worktree as "
            "`.artifacts/` (a symlink hidden from git). Use either path; never create notes inside `.claude/`, `.cursor/` or a worktree.\n\n"
            "Agent memory lives in `~/.agents/memory/`. Read its `MEMORY.md` before multi-step work.")


def bot(a, **_):
    b = a["bot"]
    if not b["enabled"]:
        return ""
    name = b["name"]
    lines = [f"## {name[0].upper() + name[1:]}",
             f"In a job run by {name}, follow this file except where its brief or policy say otherwise, and only on these points:"]
    lines += [f"- {ans.BOT_EXCEPTIONS[e]}" for e in b["exceptions"]]
    return "\n".join(lines)


RENDERERS = {"language": language, "voice": voice, "harnesses": harnesses, "rules": rules,
             "engineering": engineering, "projects": projects, "bot": bot}


def render_block(name, a, **ctx):
    return RENDERERS[name](a, **ctx)


def render_agents(a, **ctx):
    parts = []
    for name in BLOCK_ORDER:
        body = render_block(name, a, **ctx)
        if body:
            parts.append(wrap(name, body))
    return FRONTMATTER + "\n" + "\n\n".join(parts) + "\n\n" + FOOTER


def user_rules(a):
    lang = a["language"]
    first = ("Reply to me in the language of my latest message" if lang["reply"] == "mirror"
             else f"Always reply to me in {lang['reply_language']}")
    style = a["voice"]["style"]
    if style == "plain":
        tail = ", plainly and concisely: lead with the result, no filler."
    elif style == "custom":
        tail = ". Follow the voice section of ~/.agents/AGENTS.md."
    else:
        tail = ", caveman style: terse fragments, no headings or bold in short answers, no filler, full technical accuracy."
    return ("Before your first action in any session, read ~/.agents/AGENTS.md and every file in ~/.agents/rules/, and follow them. "
            f"{first}{tail} ~/.agents takes precedence over these User Rules and over any personal rule outside it; "
            "the repository's own versioned rules still apply.\n")
