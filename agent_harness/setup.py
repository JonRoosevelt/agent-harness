import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import answers as ans
from . import draft, render, rulesrc, skillsrc, template, transfer
from . import tui as tui_mod
from .fetch import GitFetcher
from .finish import apply_check_report, short
from .prompt import Prompt, Quit
from .skillsrc import SkillError
from .wizard import Ctx, collect

OWNED_KEYS = (
    "harnesses", "instructions", "rules", "skills", "claude", "memory_dir", "projects_dir", "code_roots", "artifacts_exclude",
    "cursor_hooks", "cursor_user_rules", "bot",
)
BOT_EXCLUDE = ["logs", ".env", "secrets.json", "*.lock"]
DEFAULT_EXPORT_DIR = "~/Desktop"
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "skills")
GIT_URL = re.compile(r"^(?:https?|ssh|git)://|^[\w.-]+@[\w.-]+:")


class SetupError(Exception):
    pass


def expand(path, home):
    return os.path.abspath(home + path[1:] if path == "~" or path.startswith("~/") else path)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def _read(path):
    with open(path) as f:
        return f.read()


def load_answers(path):
    try:
        with open(path) as f:
            data = json.loads(template.strip_comments(f.read()))
    except (OSError, json.JSONDecodeError) as e:
        raise SetupError(f"cannot read answers {path}: {e}") from e
    if not isinstance(data, dict):
        raise SetupError(f"{path}: expected a JSON object")
    return data


def _resolve_skill(raw, ctx, notes):
    if isinstance(raw, dict) and "source" in raw:
        return [raw]
    if isinstance(raw, str):
        raw = {"spec": raw}
    if not isinstance(raw, dict) or "spec" not in raw:
        raise SetupError(f"skills.entries: expected a spec string or an object with spec or source, got {raw!r}")
    sctx = ctx.skill_ctx()
    kind, value = skillsrc.interpret(raw["spec"], sctx)
    if kind == "remote":
        return skillsrc.resolve_remote(value, ctx.fetcher, ctx.profile_dir, raw.get("pick"))
    if kind == "name":
        hits = [h for h in skillsrc.search_cli(value) if h[1] == value]
        if not hits:
            raise SkillError(f"no public skill named {value!r}; give owner/repo")
        return skillsrc.resolve_remote(skillsrc.parse_remote(hits[0][0]), ctx.fetcher, ctx.profile_dir, [value])
    out = []
    for f in skillsrc.local_skills(value, sctx):
        if raw.get("pick") and f.name not in raw["pick"]:
            continue
        action = raw.get("action") or ("link" if f.kind == "git" else f.action)
        entry = skillsrc.apply_found(f, action, sctx, ctx.fetcher, notes, ctx.moves)
        if entry:
            out.append(entry)
    return out


def resolve_skills(a, ctx, notes):
    entries, seen = [], {}
    for raw in a["skills"]["entries"]:
        for entry in _resolve_skill(raw, ctx, notes):
            name = entry["name"]
            if name in seen:
                notes.append(f"skill {name} listed twice: kept the first ({seen[name]}), ignored the later one")
                continue
            seen[name] = entry["source"].get("repo") or entry["source"].get("path", "")
            entries.append(entry)
    for name in a["skills"]["bundled"]:
        src = os.path.join(BUNDLED, name)
        if name in seen:
            continue
        if not os.path.isdir(src):
            notes.append(f"bundled skill {name} not found next to the tool; skipped")
            continue
        dest = os.path.join(ctx.profile_dir, "skills", name)
        if not os.path.exists(dest):
            shutil.copytree(src, dest)
        entries.append({"name": name, "source": {"kind": "local", "path": os.path.join("skills", name)}})
    return entries


def resolve_rules(a, ctx):
    files, public, resolved = [], [], []
    for entry in ans.rule_entries(a):
        r = entry if isinstance(entry, dict) else rulesrc.resolve_rule(entry, ctx.home, ctx.fetcher, ctx.profile_dir)
        if r["file"] in files:
            continue
        files.append(r["file"])
        if r.get("public"):
            public.append(r["public"])
        resolved.append(r)
    return files, public, resolved


def compile_profile(a, rule_files, rule_public, skills):
    p = {"version": 1, "harnesses": ans.adapters(a), "instructions": "AGENTS.md"}
    rules = {"dir": "rules", "files": rule_files}
    if rule_public:
        rules["public"] = rule_public
    p["rules"] = rules
    p["skills"] = skills
    if a["plugins"]["entries"] and "claude" in p["harnesses"]:
        p["claude"] = {"plugins": {"marketplaces": list(a["plugins"]["marketplaces"]), "plugins": list(a["plugins"]["entries"])}}
    p["memory_dir"] = a["projects"]["memory_dir"]
    p["projects_dir"] = a["projects"]["projects_dir"]
    p["code_roots"] = list(a["projects"]["code_roots"])
    p["artifacts_exclude"] = list(a["projects"]["artifacts_exclude"])
    if "cursor" in p["harnesses"]:
        i = a["integrations"]
        p["cursor_hooks"] = {"instructions": i["instructions_hook"], "rtk": i["rtk"], "code_review_graph": i["code_review_graph"]}
        p["cursor_user_rules"] = "cursor/user-rules.txt"
    b = a["backup"]
    backup = {}
    if b["export_dir"] != DEFAULT_EXPORT_DIR:
        backup["export_dir"] = b["export_dir"]
    if b["with_secrets"]:
        backup["with_secrets"] = True
    if b["secrets"]:
        backup["secrets"] = list(b["secrets"])
    if a["bot"]["enabled"]:
        p["bot"] = {"dir": a["bot"]["dir"]}
        backup["extra"] = [{"path": a["bot"]["dir"], "exclude": BOT_EXCLUDE}]
    if backup:
        p["backup"] = backup
    return p


def merge_profile(existing, compiled, extra):
    out = {}
    for key, value in compiled.items():
        out[key] = value
    for key, value in existing.items():
        if key in OWNED_KEYS and key not in compiled:
            continue
        if key == "cursor_hooks" and "extra" in value and key in compiled:
            out[key] = {**compiled[key], "extra": value["extra"]}
        elif key == "backup" and key in compiled:
            out[key] = ans.merge(value, compiled[key])
        elif key not in out:
            out[key] = value
    return ans.merge(out, extra)


def write_agents(a, ctx, rule_files, blocks):
    path = os.path.join(ctx.profile_dir, "AGENTS.md")
    label = short(ctx.profile_dir, ctx.home)
    fresh = render.render_agents(a, profile_label=label, rule_files=[os.path.basename(f) for f in rule_files])
    if not os.path.exists(path):
        _write(path, fresh)
        return
    text = _read(path)
    if not render.has_markers(text):
        ctx.notes.append("AGENTS.md has no agent-harness markers (hand-written): left untouched.")
        return
    names = [os.path.basename(f) for f in rule_files]
    for name in blocks:
        body = render.render_block(name, a, profile_label=label, rule_files=names)
        text, _ = render.replace_block(text, name, body)
    _write(path, text)


def write_user_rules(a, ctx, previous):
    path = os.path.join(ctx.profile_dir, "cursor", "user-rules.txt")
    new = render.user_rules(a)
    if os.path.exists(path):
        if previous is None or _read(path) != render.user_rules(previous):
            if _read(path) != new:
                ctx.notes.append("cursor/user-rules.txt was edited by hand: left as is (delete it to regenerate).")
            return
    _write(path, new)


def place_instructions(a, ctx):
    src = a["instructions_file"]
    if not src:
        return
    src = expand(src, ctx.home)
    dest = os.path.join(ctx.profile_dir, "AGENTS.md")
    if not os.path.isfile(src):
        raise SetupError(f"instructions_file {src} does not exist")
    if os.path.abspath(src) != os.path.abspath(dest) and not os.path.exists(dest):
        shutil.copy2(src, dest)


def link_personal_rule(a, ctx):
    rules = os.path.join(ctx.profile_dir, "rules")
    link = os.path.join(rules, "personal.mdc")
    if "cursor" in ans.adapters(a) and not os.path.lexists(link):
        os.makedirs(rules, exist_ok=True)
        os.symlink(os.path.join("..", "AGENTS.md"), link)


def generate(a, ctx, previous=None, only=None):
    pd = ctx.profile_dir
    os.makedirs(pd, exist_ok=True)
    notes = ctx.notes
    place_instructions(a, ctx)
    rule_files, rule_public, rules_resolved = resolve_rules(a, ctx)
    skills = resolve_skills(a, ctx, notes)
    skillsrc.execute_moves(ctx.moves, ctx.skill_ctx(), notes)
    for key in ("memory_dir", "projects_dir"):
        folder = a["projects"][key]
        os.makedirs(expand(folder, ctx.home) if folder.startswith(("~", "/")) else os.path.join(pd, folder), exist_ok=True)
    blocks = render.BLOCK_ORDER if only is None else render.SECTION_BLOCKS.get(only, ())
    if blocks:
        write_agents(a, ctx, rule_files, blocks)
    link_personal_rule(a, ctx)
    if "cursor" in ans.adapters(a):
        write_user_rules(a, ctx, previous)
    compiled = compile_profile(a, rule_files, rule_public, skills)
    file = os.path.join(pd, "profile.json")
    existing = json.loads(_read(file)) if os.path.exists(file) else {}
    _write(file, json.dumps(merge_profile(existing, compiled, a["profile_extra"]), indent=2) + "\n")
    saved = json.loads(json.dumps(a))
    saved["rules"]["entries"] = rules_resolved
    saved["skills"]["entries"] = skills
    _write(os.path.join(pd, "answers.json"), json.dumps(saved, indent=2) + "\n")
    return file


def is_empty(path):
    return not os.path.isdir(path) or not os.listdir(path)


def import_profile(source, ctx):
    pd = ctx.profile_dir
    if source.endswith(".zip") and os.path.isfile(expand(source, ctx.home)):
        try:
            restored = transfer.import_zip(expand(source, ctx.home), ctx.home, pd)
        except transfer.TransferError as e:
            raise SetupError(f"import failed: {e}") from e
        print(restored.manifest)
        return os.path.join(restored.profile_dir, "profile.json")
    if GIT_URL.match(source):
        _require_empty(ctx)
        done = subprocess.run(["git", "clone", "-q", source, pd], capture_output=True, text=True)
        if done.returncode:
            raise SetupError(f"git clone failed: {done.stderr.strip()[:200]}")
    elif os.path.isdir(expand(source, ctx.home)):
        src = expand(source, ctx.home)
        if os.path.realpath(src) != os.path.realpath(pd):
            _require_empty(ctx)
            shutil.copytree(src, pd, symlinks=True, dirs_exist_ok=True)
    else:
        raise SetupError(f"{source} is not a zip, a folder or a git URL")
    file = os.path.join(pd, "profile.json")
    if not os.path.isfile(file):
        raise SetupError(f"no profile.json in {short(pd, ctx.home)}")
    return file


def _require_empty(ctx):
    if not is_empty(ctx.profile_dir) and not ctx.force:
        raise SetupError(f"{short(ctx.profile_dir, ctx.home)} is not empty; use --force to write into it or --profile for another folder")


def _make_tui(args, interactive, input_fn, out):
    if not interactive or input_fn is not input or out is not print:
        return None
    if not tui_mod.wanted(getattr(args, "plain", False), os.environ, sys.stdin, sys.stdout):
        return None
    return tui_mod.Tui()


def run_setup(args, home, input_fn=input, out=print, fetcher=None, which=shutil.which, tui=None):
    interactive = not args.answers and not args.import_source
    tui = tui or _make_tui(args, interactive, input_fn, out)
    prompt = Prompt(interactive, input_fn, out, home, tui)
    own = fetcher is None
    fetcher = fetcher or GitFetcher()
    pd = expand(args.profile, home)
    ctx = Ctx(home, pd, prompt, fetcher, which, force=args.force)
    if interactive and not args.answers_template:
        log = os.path.join(home, ".agent-harness", time.strftime("setup-%Y%m%d-%H%M%S.log"))
        prompt.start_log(log)
        out(f"Session log: {short(log, home)}")
    try:
        return _run(args, ctx, interactive, out)
    except Quit:
        saved = os.path.exists(ctx.draft_path) if ctx.draft_path else False
        out("\nStopped. Nothing was written." + (f" Your answers are saved in {short(ctx.draft_path, home)}; run setup again to resume." if saved else ""))
        return 130
    except (SetupError, ans.AnswersError, SkillError) as e:
        print(f"setup failed: {e}")
        return 2
    finally:
        if prompt.log_path:
            out(f"Session log: {short(prompt.log_path, home)}")
        if own:
            fetcher.close()


def write_template(args, home, which):
    path = expand(args.answers_template, home)
    if os.path.exists(path) and not args.force:
        raise SetupError(f"{short(path, home)} exists; use --force to overwrite it")
    _write(path, template.render(home, which))
    print(f"Wrote {path}. Edit it (every field has a comment), then run:\n  agent-harness setup --answers {path}")
    return 0


def _offer_resume(ctx, out):
    saved = draft.load(ctx.draft_path)
    if not saved:
        return None, False
    try:
        ans.resolve(ctx.home, saved["answers"], ctx.which)
    except ans.AnswersError:
        return None, False
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(ctx.draft_path)))
    pick = ctx.prompt.choice(f"Found an unfinished setup from {when} ({short(ctx.draft_path, ctx.home)})", {
        "resume": "resume where it stopped", "restart": "start over (ignore the draft)", "discard": "delete the draft and quit"}, "resume")
    if pick == "discard":
        draft.delete(ctx.draft_path)
        out("Draft deleted.")
        return None, True
    if pick == "restart":
        draft.delete(ctx.draft_path)
        return None, False
    return saved, False


def _run(args, ctx, interactive, out):
    home, pd = ctx.home, ctx.profile_dir
    if args.answers_template:
        return write_template(args, home, ctx.which)
    provided = load_answers(expand(args.answers, home)) if args.answers else {}
    if args.edit:
        return _edit(args, ctx, provided)
    source = args.import_source
    resume = None
    if interactive:
        if ctx.prompt.tui:
            out("agent-harness setup: arrows move, Space ticks, Enter accepts the highlighted (recommended) answer. Ctrl+C asks before quitting. --plain for line prompts.\n")
        else:
            out("agent-harness setup: Enter accepts the recommended answer in [brackets]. Ctrl+C asks before quitting.\n")
        ctx.draft_path = draft.path_for(pd)
        resume, stop = _offer_resume(ctx, out)
        if stop:
            return 0
        if not resume and ctx.prompt.choice("Start from", {"new": "a new profile (answer the questions)",
                                                           "import": "an existing profile (migration zip, folder or private git URL)"}, "new") == "import":
            source = ctx.prompt.text("Where is it?", "", path=True)
    if source:
        file = import_profile(source, ctx)
        return apply_check_report(file, home, not args.no_apply, ctx.fetcher)
    _require_empty(ctx)
    a = collect(ctx, provided, resume=resume)
    pristine = is_empty(pd)
    try:
        file = generate(a, ctx)
    except (SetupError, SkillError, OSError):
        if pristine:
            shutil.rmtree(pd, ignore_errors=True)
        raise
    if ctx.draft_path:
        draft.delete(ctx.draft_path)
    out(f"\nWrote {short(file, home)} and the profile folder {short(pd, home)}.")
    for note in ctx.notes:
        out(f"note: {note}")
    return apply_check_report(file, home, not args.no_apply, ctx.fetcher)


def _edit(args, ctx, provided):
    home, pd = ctx.home, ctx.profile_dir
    section = args.edit
    if section not in ans.SECTIONS:
        raise SetupError(f"--edit takes one of: {', '.join(ans.SECTIONS)}")
    saved_path = os.path.join(pd, "answers.json")
    if not os.path.isfile(saved_path):
        raise SetupError(f"{short(saved_path, home)} not found: this profile was not made by setup; edit profile.json by hand or run setup --answers")
    previous = ans.resolve(home, load_answers(saved_path), ctx.which, detected=[])
    merged = ans.merge(load_answers(saved_path), {section: provided[section]} if section in provided else {})
    a = collect(ctx, merged, only=section)
    generate(a, ctx, previous=previous, only=section)
    print(f"Updated {section} in {short(saved_path, home)} and profile.json.")
    for note in ctx.notes:
        print(f"note: {note}")
    return apply_check_report(os.path.join(pd, "profile.json"), home, not args.no_apply, ctx.fetcher)
