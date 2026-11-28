import os
import shutil
import textwrap
from dataclasses import dataclass, field

from . import answers as ans
from . import draft, plugins, rulesrc, skillsrc
from .prompt import Back, Quit
from .skillsrc import SkillError

KIND_LABEL = {
    "profile": "already in your profile", "git": "in a git repo", "cli": "installed by the skills CLI",
    "plugin": "installed by a plugin", "builtin": "built into a harness", "loose": "plain folder",
}
ACTION_TEXT = {
    "keep": "keep", "link": "link, no copy", "record": "record its public source", "move": "move into the profile, leave a symlink",
    "skip": "leave out", "ignore": "ignore",
}


@dataclass
class Ctx:
    home: str
    profile_dir: str
    prompt: object
    fetcher: object
    which: object
    force: bool = False
    notes: list = field(default_factory=list)
    moves: list = field(default_factory=list)
    only: str = None
    draft_path: str = None
    suggested: list = None

    def say(self, text=""):
        self.prompt.say(text)

    def skill_ctx(self):
        return skillsrc.Ctx(self.home, self.profile_dir)


def table(rows, headers):
    widths = [max(len(str(r[i])) for r in [headers, *rows]) for i in range(len(headers))]
    lines = ["  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip() for r in [headers, *rows]]
    return "\n".join("  " + line for line in lines)


def ask_harnesses(ctx, a):
    p = ctx.prompt
    detected = ans.detect_harnesses(ctx.home, ctx.which)
    p.say(f"Detected here: {', '.join(ans.HARNESS_IDS[h] for h in detected) or 'none'}.")
    a["harnesses"] = p.multi("Which harnesses should be wired?", ans.HARNESS_IDS, a["harnesses"])


def ask_language(ctx, a):
    p, lang = ctx.prompt, a["language"]
    lang["reply"] = p.choice("Which language should replies use?",
                             {"mirror": "the language of each message of mine", "fixed": "always the same language"}, lang["reply"])
    if lang["reply"] == "fixed":
        lang["reply_language"] = p.text("Which language?", lang["reply_language"] or "English")
    lang["artifacts"] = p.text("Language for text other people read (code, commits, PRs, tickets, docs)", lang["artifacts"])


def ask_voice(ctx, a):
    p, v = ctx.prompt, a["voice"]
    v["style"] = p.choice("How should replies sound?", {
        "plain": "plain and concise", "caveman-lite": "caveman lite (terse, light)", "caveman-full": "caveman full (terse fragments)",
        "caveman-ultra": "caveman ultra (as short as possible)", "custom": "my own text"}, v["style"])
    if v["style"] == "custom":
        v["custom"] = p.text("Describe the voice in a sentence or two", v["custom"])
    v["headings"] = "allow" if p.yesno("Allow headings in short answers?", v["headings"] == "allow") else "avoid"
    v["tables"] = "allow" if p.yesno("Allow tables?", v["tables"] == "allow") else "avoid"
    v["closing_questions"] = p.yesno("Allow closing offers and questions (\"Want me to...?\")?", v["closing_questions"])
    v["report"] = p.yesno("End multi-step runs with a short report?", v["report"])
    if v["report"]:
        v["report_headings"] = p.words("Report headings", v["report_headings"])


def ask_engineering(ctx, a):
    p, e = ctx.prompt, a["engineering"]
    e["simplest"] = p.yesno("Simplest-solution mode (ponytail rule: least code that works)?", e["simplest"])
    e["comments"] = p.choice("Comment policy?", {
        "why-only": "only a non-obvious why, no narration", "normal": "no rule"}, e["comments"])
    e["commit_policy"] = p.choice("Commit and push policy?", {
        "ask": "always ask first", "workflows": "autonomous only inside named workflows", "autonomous": "autonomous when checks pass"},
        e["commit_policy"])
    if e["commit_policy"] == "workflows":
        e["commit_workflows"] = p.words("Workflow names (skills or jobs)", e["commit_workflows"])


def ask_rules(ctx, a):
    p = ctx.prompt
    refresh_rules(ctx, a)
    entries = ans.rule_entries(a)
    ctx.say("Rule files are loaded by every harness. Each entry is a public name "
            f"({', '.join(rulesrc.known())}), owner/repo/path/to/file.mdc, or a local file.")
    ctx.say("Current rules: " + (", ".join(_rule_label(e) for e in entries) or "none"))
    if entries and not p.yesno("Keep them?", True):
        entries = []
    while True:
        spec = p.text("Add a rule (Enter to finish)", "", path=True)
        if not spec:
            break
        if rulesrc.understood(spec, ctx.home):
            entries.append(spec)
        else:
            ctx.say(f"  not a known name, local file or owner/repo/path/to/file.mdc: {spec}")
    a["rules"]["entries"] = entries
    ctx.suggested = ans.derived_rules(a)


def refresh_rules(ctx, a):
    derived = ans.derived_rules(a)
    if ctx.suggested is not None and a["rules"]["entries"] == ctx.suggested:
        a["rules"]["entries"] = derived
    ctx.suggested = derived


def _rule_label(entry):
    return entry if isinstance(entry, str) else entry.get("file", "?")


def _search_pick(ctx, query):
    p = ctx.prompt
    try:
        hits = skillsrc.search_cli(query)
    except SkillError as e:
        ctx.say(f"  {e}; type owner/repo (or owner/repo/path) instead.")
        return None
    top = hits[:10]
    key = p.choice(f"Search results for {query}:", {str(i): f"{repo}@{skill} ({n} installs)" for i, (repo, skill, n) in enumerate(top, 1)}, "1")
    repo, skill, _ = top[int(key) - 1]
    return {"spec": repo, "pick": [skill]}


def _propose(ctx, founds, overrides):
    sctx = ctx.skill_ctx()
    rows = [(f.name, KIND_LABEL[f.kind] + (f", {f.detail}" if f.kind in ("git", "cli", "plugin") else ""),
             ACTION_TEXT[overrides.get(f.path, f.action)]) for f in founds]
    ctx.say(table(rows, ("skill", "where it comes from", "proposed")))
    accept = ctx.prompt.yesno("Take the proposed actions?", True)
    chosen = []
    for f in founds:
        action = overrides.get(f.path, f.action)
        if action == "ignore":
            continue
        if not accept:
            if action == "skip" and f.kind == "git":
                action = "link" if ctx.prompt.yesno(f"{f.name} already loads inside its repo. Also make it global?", False) else "skip"
            elif action != "skip" and not ctx.prompt.yesno(f"{f.name}: {ACTION_TEXT[action]}?", True):
                action = "skip"
        if action != "skip":
            chosen.append((f, action))
    moves = [f for f, action in chosen if action == "move"]
    if moves:
        ctx.say("These folders will be moved; the old path becomes a symlink, so everything that reads it keeps working:")
        for f in moves:
            ctx.say("  " + skillsrc.move_notice(f, sctx))
        if not ctx.prompt.yesno("Go ahead with the move(s)?", True):
            chosen = [(f, action) for f, action in chosen if action != "move"]
    return chosen


def _pick_winner(ctx, name, labels):
    ctx.say(f"{name} exists in {len(labels)} places. With both active the agent may load either one and you can't tell which. "
            "Whichever you keep, a copy inside a repo still loads when you work in that repo, and check will warn about it.")
    key = ctx.prompt.choice(f"Keep which {name}? The others stay out of your profile.", {str(i): l for i, l in enumerate(labels, 1)}, "1")
    return int(key) - 1


def _label(f, home):
    return f"{KIND_LABEL[f.kind]}: {skillsrc.tilde(f.path, home)}"


def _entry_name(entry):
    return entry.get("name") if isinstance(entry, dict) and "source" in entry else None


def ask_skills(ctx, a):
    p, s = ctx.prompt, a["skills"]
    roots = p.words("Folders holding your git checkouts (to find team skills; also used for .artifacts)", a["projects"]["code_roots"], path=True)
    a["projects"]["code_roots"] = roots
    cands = [(_entry_name(e), "already in your answers", e) for e in s["entries"]]
    founds = [f for f in skillsrc.scan(ctx.skill_ctx(), [os.path.expanduser(r.replace("~", ctx.home, 1)) for r in roots]) if f.kind != "profile"]
    overrides = {}
    for name, group in skillsrc.duplicates(founds).items():
        win = _pick_winner(ctx, name, [_label(f, ctx.home) for f in group])
        overrides.update({f.path: "skip" for i, f in enumerate(group) if i != win})
    if founds:
        ctx.say("Skills found on this machine:")
        cands += _local_cands(ctx, founds, overrides)
    else:
        ctx.say("No existing skills found on this machine.")
    while True:
        spec = p.text("Add a skill (public name, owner/repo[/path], git URL or local path; Enter to finish)", "", path=True)
        if not spec:
            break
        cands += _add_skill(ctx, spec)
    s["entries"] = _dedupe(ctx, cands)
    bundled = {"harness-check": "harness-check: when and how to run `agent-harness check`",
               "harness-migrate": "harness-migrate: moving this setup to a new machine"}
    s["bundled"] = p.multi("Install the two maintenance skills?", bundled, s["bundled"])


def _local_cands(ctx, founds, overrides):
    return [(f.name, _label(f, ctx.home), {"spec": skillsrc.tilde(f.path, ctx.home), "action": action})
            for f, action in _propose(ctx, founds, overrides)]


def _dedupe(ctx, cands):
    seen, unique = set(), []
    for c in cands:
        if repr(c[2]) not in seen:
            seen.add(repr(c[2]))
            unique.append(c)
    by_name = {}
    for c in unique:
        if c[0]:
            by_name.setdefault(c[0], []).append(c)
    drop = set()
    for name, group in by_name.items():
        if len(group) > 1:
            win = _pick_winner(ctx, name, [c[1] for c in group])
            drop.update(id(c) for i, c in enumerate(group) if i != win)
    return [c[2] for c in unique if id(c) not in drop]


def _add_skill(ctx, spec):
    kind, value = skillsrc.interpret(spec, ctx.skill_ctx())
    try:
        if kind == "name":
            picked = _search_pick(ctx, spec)
            return [(picked["pick"][0], f"{picked['spec']} (search)", picked)] if picked else []
        if kind == "remote":
            _, found = skillsrc.list_remote(value, ctx.fetcher)
            pick = _pick_from(ctx, spec, sorted(found))
            return [(n, f"{spec}: {n}", {"spec": spec, "pick": [n]}) for n in pick]
        return _local_cands(ctx, skillsrc.local_skills(value, ctx.skill_ctx()), {})
    except SkillError as e:
        ctx.say(f"  {e}")
        return []


def _pick_from(ctx, spec, names):
    if not names:
        raise SkillError(f"no SKILL.md found in {spec}")
    if len(names) == 1:
        ctx.say(f"  {spec} holds one skill: {names[0]}")
        return names
    return ctx.prompt.multi(f"{spec} holds {len(names)} skills. Which to take?", {n: n for n in names}, [])


def ask_plugins(ctx, a):
    p, pl = ctx.prompt, a["plugins"]
    if "claude" not in ans.adapters(a):
        return
    ctx.say("Claude Code plugins are recorded as name@marketplace; apply prints the install commands for the ones missing.")
    if not pl["entries"]:
        markets, entries = plugins.from_settings(ctx.home)
        enabled = [e for e in entries if e["enabled"]]
        if enabled and p.yesno(f"Found {len(enabled)} enabled plugins in your Claude settings ({', '.join(e['name'] for e in enabled)}). Record them?", True):
            pl["entries"], pl["marketplaces"] = enabled, markets
    known = {m["name"] for m in pl["marketplaces"]}
    while True:
        name = p.text("Add a plugin (name@marketplace; Enter to finish)", "")
        if not name:
            break
        if "@" not in name:
            ctx.say("  expected name@marketplace")
            continue
        market = name.split("@", 1)[1]
        if market not in known:
            source = p.text(f"Where is marketplace {market} (owner/repo, git URL or path; Enter if Claude Code already has it)", "")
            if source:
                pl["marketplaces"].append({"name": market, "source": source})
            known.add(market)
        pl["entries"].append({"name": name, "enabled": True})


def ask_projects(ctx, a):
    p, pr = ctx.prompt, a["projects"]
    if ctx.only == "projects":
        pr["code_roots"] = p.words("Folders holding your git checkouts (.artifacts links go into them)", pr["code_roots"], path=True)
    pr["artifacts_exclude"] = p.words("Repos that must NOT get a .artifacts folder", pr["artifacts_exclude"])
    pr["memory_dir"] = p.text("Where does agent memory live (folder inside the profile, or a path)?", pr["memory_dir"], path=True)


def ask_integrations(ctx, a):
    p, i = ctx.prompt, a["integrations"]
    if "cursor" not in ans.adapters(a):
        return
    i["instructions_hook"] = p.yesno("Cursor session hook that injects AGENTS.md and links .artifacts?", i["instructions_hook"])
    found = ans.detect_binaries(ctx.which)
    for key, binary in ans.INTEGRATION_BINARIES.items():
        if not found[key]:
            ctx.say(f"  {binary} not found on PATH: skipping its Cursor hook.")
            i[key] = False
            continue
        i[key] = p.yesno(f"Cursor hook for {binary} (found on PATH)?", i[key])


def ask_bot(ctx, a):
    p, b = ctx.prompt, a["bot"]
    b["enabled"] = p.yesno("Do you run a bot with its own profile folder (optional)?", b["enabled"])
    if not b["enabled"]:
        return
    b["dir"] = p.text("Path to the bot's profile folder", b["dir"], path=True)
    b["name"] = p.text("What do you call the bot?", b["name"])
    b["exceptions"] = p.multi("Which exceptions apply in bot jobs?", ans.BOT_EXCEPTIONS, b["exceptions"])


def ask_backup(ctx, a):
    p, b = ctx.prompt, a["backup"]
    b["export_dir"] = p.text("Folder for export zips", b["export_dir"], path=True)
    b["with_secrets"] = p.yesno("Include secrets (encrypted with a passphrase) in exports by default?", b["with_secrets"])
    b["secrets"] = p.words("Extra secret files to include when exporting", b["secrets"], path=True)


ASKERS = {
    "harnesses": ask_harnesses, "language": ask_language, "voice": ask_voice, "engineering": ask_engineering,
    "rules": ask_rules, "skills": ask_skills, "plugins": ask_plugins, "projects": ask_projects, "integrations": ask_integrations,
    "bot": ask_bot, "backup": ask_backup,
}


def summary(a):
    lang, v, e, pr, bk = a["language"], a["voice"], a["engineering"], a["projects"], a["backup"]
    reply = f"replies in {lang['reply_language']}" if lang["reply"] == "fixed" else "replies mirror each message"
    voice = v["style"] + f"; headings {v['headings']}, tables {v['tables']}; report {'on' if v['report'] else 'off'}"
    commits = e["commit_policy"] + (f" ({', '.join(e['commit_workflows'])})" if e["commit_policy"] == "workflows" else "")
    rows = [
        ("harnesses", ", ".join(ans.HARNESS_IDS[h] for h in a["harnesses"]) or "none"),
        ("language", f"{reply}; text others read: {lang['artifacts']}"),
        ("voice", voice),
        ("engineering", f"simplest {'on' if e['simplest'] else 'off'}; comments {e['comments']}; commits {commits}"),
        ("rules", ", ".join(_rule_label(r) for r in ans.rule_entries(a)) or "none"),
        ("skills", f"{len(a['skills']['entries'])} entries; maintenance skills: {', '.join(a['skills']['bundled']) or 'none'}"),
        ("plugins", f"{len(a['plugins']['entries'])} recorded"),
        ("projects", f"checkouts in {', '.join(pr['code_roots']) or 'none'}; memory in {pr['memory_dir']}"),
        ("integrations", ", ".join(k for k, on in a["integrations"].items() if on) or "none"),
        ("bot", f"{a['bot']['name']} at {a['bot']['dir']}" if a["bot"]["enabled"] else "none"),
        ("backup", f"exports to {bk['export_dir']}; secrets {'included' if bk['with_secrets'] else 'left out'}"),
    ]
    width = max(len(name) for name, _ in rows)
    cols = max(60, shutil.get_terminal_size((100, 32)).columns - 1)
    pad = " " * (width + 4)
    return "\n".join(textwrap.fill(text, cols, initial_indent=f"  {name.ljust(width)}  ", subsequent_indent=pad,
                                   break_long_words=False, break_on_hyphens=False) for name, text in rows)


def _redo(ctx, a, section):
    try:
        ASKERS[section](ctx, a)
    except Back:
        pass
    refresh_rules(ctx, a)


def _confirm(ctx, a):
    while True:
        ctx.say("\nSummary:")
        ctx.say(summary(a))
        pick = ctx.prompt.review(list(ASKERS))
        if pick == "write":
            return
        if pick == "quit":
            raise Quit()
        ctx.say(f"\n== {pick} ==")
        _redo(ctx, a, pick)


def collect(ctx, provided, only=None, resume=None):
    p = ctx.prompt
    a = ans.resolve(ctx.home, resume["answers"] if resume else provided, ctx.which)
    ctx.only = only
    if not p.interactive:
        return ans.validate(a)
    sections = [only] if only else list(ans.SECTIONS)
    i = min(resume["index"], len(sections)) if resume else 0
    history = [h for h in resume["history"] if h < len(sections)] if resume else []
    ctx.suggested = resume["suggested"] if resume else None
    p.back_ok = True
    if ctx.draft_path and not only:
        p.before = lambda: draft.save(ctx.draft_path, a, i, history, ctx.suggested)
    while i < len(sections):
        ctx.say(f"\n[{i + 1}/{len(sections)}] {sections[i]}")
        asked = p.asked
        try:
            ASKERS[sections[i]](ctx, a)
        except Back:
            if p.asked == asked and history:
                i = history.pop()
            elif p.asked == asked:
                ctx.say("  nothing earlier to go back to")
            continue
        if p.asked > asked:
            history.append(i)
        i += 1
    refresh_rules(ctx, a)
    if not only:
        _confirm(ctx, a)
    p.back_ok, p.before = False, None
    return ans.validate(a)
