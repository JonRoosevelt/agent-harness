import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass

from . import vendor
from .fetch import FetchError, Remote, parse_remote
from .repos import checkouts, git

SKILL_FILE = "SKILL.md"
GLOBAL_LOCATIONS = (".agents/skills", ".claude/skills", ".cursor/skills", ".codex/skills", ".gemini/config/skills")
REPO_LOCATIONS = (".agents/skills", ".claude/skills", ".cursor/skills")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SEARCH_LINE = re.compile(r"^(\S+/\S+)@(\S+)\s+([\d.,]+[KkMm]?)\s+installs")


class SkillError(Exception):
    pass


class NeedPick(SkillError):
    def __init__(self, spec, names):
        super().__init__(f"{spec} holds several skills ({', '.join(names)}); name the ones to take with \"pick\"")
        self.names = names


@dataclass
class Found:
    name: str
    path: str
    kind: str
    detail: str = ""
    entry: object = None
    team: bool = False

    @property
    def action(self):
        if self.kind == "profile":
            return "keep"
        if self.kind == "builtin":
            return "ignore"
        if self.kind == "git":
            return "skip" if self.team else "link"
        if self.kind in ("cli", "plugin"):
            return "record" if self.entry else "skip"
        return "move"


@dataclass
class Ctx:
    home: str
    profile_dir: str

    def __post_init__(self):
        self.cli_lock = _read_json(os.path.join(self.home, ".agents", ".skill-lock.json")).get("skills", {})
        self.plugins = _plugins(self.home)


def _read_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _plugins(home):
    root = os.path.join(home, ".claude", "plugins")
    installed = _read_json(os.path.join(root, "installed_plugins.json")).get("plugins", {})
    markets = _read_json(os.path.join(root, "known_marketplaces.json"))
    out = []
    for key, installs in installed.items():
        plugin, _, market = key.partition("@")
        source = markets.get(market, {}).get("source", {})
        if source.get("source") != "github" or not source.get("repo"):
            continue
        for inst in installs:
            where = markets[market].get("installLocation", "")
            out.append((os.path.realpath(inst["installPath"]), plugin, source["repo"], inst.get("gitCommitSha", ""), where))
    return out


def inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder + os.sep)


def tilde(path, home):
    for base in (home, os.path.realpath(home)):
        if path == base or path.startswith(base + os.sep):
            return "~" + path[len(base):]
    return path


def find_skills(root, default_name=""):
    if os.path.isfile(os.path.join(root, SKILL_FILE)):
        return {default_name or os.path.basename(root.rstrip(os.sep)): "."}
    found = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules"))
        if SKILL_FILE in files:
            found.setdefault(os.path.basename(folder), os.path.relpath(folder, root))
            dirs[:] = []
    return found


def github_entry(name, remote, path_in_repo, sha):
    repo = remote.repo if path_in_repo in ("", ".") else f"{remote.repo}/{path_in_repo}"
    source = {"kind": "github", "repo": repo, "sha": sha, "path": f"vendor/skills/{name}"}
    if remote.url:
        source["url"] = remote.url
    return {"name": name, "source": source}


def list_remote(remote, fetcher):
    try:
        co = fetcher.checkout(remote)
    except FetchError as e:
        raise SkillError(f"cannot fetch {remote.spec}: {e}") from e
    base = os.path.join(co.root, remote.subpath) if remote.subpath else co.root
    if not os.path.isdir(base):
        raise SkillError(f"{remote.subpath} does not exist in {remote.repo}")
    default = os.path.basename(remote.subpath) or remote.repo.split("/")[1]
    found = find_skills(base, default)
    prefix = remote.subpath
    return co, {n: os.path.normpath(os.path.join(prefix, rel)) if rel != "." else prefix for n, rel in found.items()}


def resolve_remote(remote, fetcher, profile_dir, pick=None):
    co, found = list_remote(remote, fetcher)
    if not found:
        raise SkillError(f"no {SKILL_FILE} found in {remote.spec}")
    names = sorted(found)
    if pick:
        missing = [n for n in pick if n not in found]
        if missing:
            raise SkillError(f"{remote.spec} has no skill {', '.join(missing)} (found: {', '.join(names)})")
        names = list(pick)
    elif len(names) > 1:
        raise NeedPick(remote.spec, names)
    entries = []
    for name in names:
        dest = os.path.join(profile_dir, "vendor", "skills", name)
        try:
            vendor.copy_from(co, found[name], dest)
        except FetchError as e:
            raise SkillError(str(e)) from e
        entries.append(github_entry(name, remote, found[name], co.sha))
    return entries


def _builtin(real, ctx):
    return (os.path.basename(real).startswith(".") or "skills-cursor" in real
            or inside(real, os.path.join(ctx.home, ".codex", "skills", ".system")))


def _plugin_entry(real, ctx):
    for install, plugin, repo, sha, market in ctx.plugins:
        if not inside(real, install):
            continue
        rel = os.path.relpath(real, install)
        for prefix in (f"plugins/{plugin}/", ""):
            if market and os.path.isdir(os.path.join(market, prefix, rel)):
                path = (prefix + rel).strip("/")
                return f"{plugin}@{repo}", {"name": os.path.basename(real), "source": {"kind": "github", "repo": f"{repo}/{path}", "sha": sha, "path": f"vendor/skills/{os.path.basename(real)}"}}
        return f"{plugin}@{repo}", None
    return "a Claude plugin", None


def classify(path, ctx):
    real = os.path.realpath(path)
    name = os.path.basename(path.rstrip(os.sep))
    if inside(real, ctx.profile_dir):
        return Found(name, real, "profile", "already in the profile")
    if inside(real, os.path.join(ctx.home, ".claude", "plugins")):
        detail, entry = _plugin_entry(real, ctx)
        return Found(name, real, "plugin", f"installed by {detail}", entry)
    if _builtin(real, ctx):
        return Found(name, real, "builtin", "built into a harness")
    top = git(real, "rev-parse", "--show-toplevel")
    if top and git(real, "ls-files", "--", "."):
        rel = os.path.relpath(real, os.path.realpath(top))
        team = any(rel.startswith(loc + os.sep) for loc in REPO_LOCATIONS)
        return Found(name, real, "git", f"git repo {tilde(top, ctx.home)}", team=team)
    lock = ctx.cli_lock.get(name)
    if lock and lock.get("source"):
        skill_dir = os.path.dirname(lock.get("skillPath", "")) or ""
        entry = {"name": name, "source": {"kind": "github", "repo": f"{lock['source']}/{skill_dir}".rstrip("/"), "sha": "", "path": f"vendor/skills/{name}"}}
        return Found(name, real, "cli", f"skills CLI, {lock['source']}", entry)
    return Found(name, real, "loose", "plain folder, no git, no tool")


def scan(ctx, code_roots=()):
    seen, out = set(), []
    folders = [os.path.join(ctx.home, loc) for loc in GLOBAL_LOCATIONS]
    for checkout in checkouts(code_roots):
        folders += [os.path.join(checkout, loc) for loc in REPO_LOCATIONS]
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            real = os.path.realpath(path)
            if name.startswith(".") or not os.path.isfile(os.path.join(real, SKILL_FILE)) or real in seen:
                continue
            seen.add(real)
            out.append(classify(path, ctx))
    return sorted(out, key=lambda f: (f.name, f.path))


def duplicates(found):
    by_name = {}
    for f in found:
        if f.kind != "builtin":
            by_name.setdefault(f.name, []).append(f)
    return {n: fs for n, fs in by_name.items() if len(fs) > 1}


def resolve_sha(entry, fetcher):
    if entry["source"].get("sha"):
        return entry
    owner_repo = "/".join(entry["source"]["repo"].split("/")[:2])
    try:
        sha = fetcher.checkout(Remote(owner_repo, url=entry["source"].get("url", ""))).sha
    except FetchError as e:
        raise SkillError(f"cannot resolve {owner_repo}: {e}") from e
    return {"name": entry["name"], "source": {**entry["source"], "sha": sha}}


def apply_found(f, action, ctx, fetcher, notes, moves):
    # Moves are only queued: a later fetch error must not leave a folder already moved out of its old place.
    if action in ("skip", "ignore"):
        return None
    if action == "keep":
        return {"name": f.name, "source": {"kind": "local", "path": os.path.relpath(f.path, ctx.profile_dir)}}
    if action == "link":
        notes.append(f"{f.name}: linked from {tilde(f.path, ctx.home)} (no copy; its git repo is the backup)")
        return {"name": f.name, "source": {"kind": "local", "path": tilde(f.path, ctx.home)}}
    if action == "record":
        notes.append(f"{f.name}: recorded as {f.entry['source']['repo']}; apply fetches it into the profile")
        return resolve_sha(f.entry, fetcher)
    dest = os.path.join(ctx.profile_dir, "skills", f.name)
    if os.path.lexists(dest):
        notes.append(f"{f.name}: {tilde(dest, ctx.home)} already exists, left {tilde(f.path, ctx.home)} where it is")
    else:
        moves.append((f.path, dest))
    return {"name": f.name, "source": {"kind": "local", "path": os.path.join("skills", f.name)}}


def execute_moves(moves, ctx, notes):
    for src, dest in moves:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(src, dest)
        os.symlink(dest, src)
        notes.append(f"moved {tilde(src, ctx.home)} into the profile and left a symlink at the old path")
    moves.clear()


def move_notice(f, ctx):
    dest = os.path.join(ctx.profile_dir, "skills", f.name)
    return f"MOVE {tilde(f.path, ctx.home)} to {tilde(dest, ctx.home)} and leave a symlink at {tilde(f.path, ctx.home)}"


def interpret(spec, ctx):
    expanded = os.path.expanduser(spec.replace("~", ctx.home, 1)) if spec.startswith("~") else spec
    if spec.startswith(("~", "/", ".")) or os.path.exists(expanded):
        return "local", os.path.abspath(expanded)
    remote = parse_remote(spec)
    if remote:
        return "remote", remote
    return "name", spec


def local_skills(path, ctx):
    if not os.path.isdir(path):
        raise SkillError(f"{path} is not a folder")
    found = find_skills(path)
    if not found:
        raise SkillError(f"no {SKILL_FILE} under {path}")
    if os.path.isfile(os.path.join(path, SKILL_FILE)):
        return [classify(path, ctx)]
    return [classify(os.path.join(path, rel), ctx) for rel in found.values()]


def search_cli(query, runner=None):
    if not shutil.which("npx") and runner is None:
        raise SkillError("npx is not installed, so the skills CLI cannot search")
    run = runner or _run_cli
    out = ANSI.sub("", run(["npx", "--yes", "skills", "find", query]))
    hits = [m.groups() for m in map(SEARCH_LINE.match, out.splitlines()) if m]
    if not hits:
        raise SkillError(f"the skills CLI found nothing for {query!r}")
    return hits


def _run_cli(argv):
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SkillError(f"the skills CLI could not run: {e}") from e
    return done.stdout
