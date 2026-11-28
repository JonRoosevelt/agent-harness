import json
import os
import re
from dataclasses import dataclass, field

HARNESSES = ("claude", "cursor", "codex", "antigravity")
TOP_KEYS = {
    "version", "harnesses", "instructions", "rules", "skills", "commands_dir", "agents_dir",
    "scripts_dir", "memory_dir", "projects_dir", "code_roots", "artifacts_exclude", "cursor_hooks",
    "cursor_user_rules", "links", "backup", "bot", "check", "probe", "claude", "integrations", "antigravity_hooks",
    "codex_config",
}
SHA = re.compile(r"^[0-9a-f]{7,40}$")


class ProfileError(Exception):
    pass


@dataclass(frozen=True)
class Skill:
    name: str
    kind: str
    path: str = ""
    repo: str = ""
    subpath: str = ""
    sha: str = ""
    url: str = ""

    def hub_dest(self, hub):
        return os.path.join(hub, "skills", self.name)

    def source(self, hub):
        return self.path if self.kind == "local" else self.hub_dest(hub)


@dataclass(frozen=True)
class Link:
    src: str
    dest: str


@dataclass(frozen=True)
class CursorHooks:
    instructions: bool = False
    rtk: bool = False
    code_review_graph: bool = False
    extra: tuple = ()


@dataclass(frozen=True)
class Plugins:
    marketplaces: tuple = ()
    plugins: tuple = ()


@dataclass(frozen=True)
class BackupExtra:
    path: str
    exclude: tuple = ()


@dataclass
class Backup:
    extra: list = field(default_factory=list)
    lean_exclude: list = field(default_factory=list)
    secrets: list = field(default_factory=list)
    export_dir: str = ""
    with_secrets: bool = False


@dataclass
class Probe:
    questions: str
    key: str = ""
    out_dir: str = ""


@dataclass
class Bot:
    dir: str
    brief: str
    policy: str


@dataclass
class CheckConfig:
    personal_paths: list = field(default_factory=list)
    personal_files: list = field(default_factory=list)
    required_skills: list = field(default_factory=list)
    stale_patterns: list = field(default_factory=list)
    probe_marker: str = ""
    allow_duplicate_skills: list = field(default_factory=list)


@dataclass
class Profile:
    base: str = ""
    file: str = ""
    harnesses: list = field(default_factory=list)
    instructions: str = ""
    rules_dir: str = ""
    rules: list = field(default_factory=list)
    rules_public: list = field(default_factory=list)
    skills: list = field(default_factory=list)
    commands_dir: str = ""
    agents_dir: str = ""
    scripts_dir: str = ""
    memory_dir: str = ""
    projects_dir: str = ""
    code_roots: list = field(default_factory=list)
    artifacts_exclude: list = field(default_factory=list)
    cursor_hooks: object = None
    cursor_user_rules: str = ""
    claude_plugins: object = None
    install_hints: dict = field(default_factory=dict)
    antigravity_hooks: str = ""
    codex_config: str = ""
    links: list = field(default_factory=list)
    backup: Backup = field(default_factory=Backup)
    bot: object = None
    check: CheckConfig = field(default_factory=CheckConfig)
    probe: object = None


class _Reader:
    def __init__(self, base, home):
        self.base = base
        self.home = home

    def path(self, value, where):
        if not isinstance(value, str) or not value:
            raise ProfileError(f"{where}: expected a non-empty path string")
        if value == "~" or value.startswith("~/"):
            value = self.home + value[1:]
        elif not os.path.isabs(value):
            value = os.path.join(self.base, value)
        return os.path.normpath(value)

    def opt_path(self, data, key):
        return self.path(data[key], key) if data.get(key) else ""

    def path_list(self, value, where):
        if not isinstance(value, list):
            raise ProfileError(f"{where}: expected a list")
        return [self.path(v, f"{where}[{i}]") for i, v in enumerate(value)]


def _object(value, where, allowed):
    if not isinstance(value, dict):
        raise ProfileError(f"{where}: expected an object")
    unknown = set(value) - allowed
    if unknown:
        raise ProfileError(f"{where}: unknown keys {sorted(unknown)}")
    return value


def _skill(raw, i, rd, where="skills", default_dir="vendor/skills"):
    where = f"{where}[{i}]"
    raw = _object(raw, where, {"name", "source"})
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise ProfileError(f"{where}.name: expected a plain folder name")
    src = _object(raw.get("source"), f"{where}.source", {"kind", "path", "repo", "sha", "url"})
    kind = src.get("kind")
    if kind == "local":
        return Skill(name, "local", path=rd.path(src.get("path"), f"{where}.source.path"))
    if kind == "github":
        repo = src.get("repo", "")
        parts = repo.split("/") if isinstance(repo, str) else []
        if len(parts) < 2 or not all(parts):
            raise ProfileError(f"{where}.source.repo: expected owner/repo or owner/repo/path")
        sha = src.get("sha", "")
        if not isinstance(sha, str) or not SHA.match(sha):
            raise ProfileError(f"{where}.source.sha: expected a commit hash")
        path = rd.path(src.get("path") or f"{default_dir}/{name}", f"{where}.source.path")
        url = src.get("url", "")
        if not isinstance(url, str):
            raise ProfileError(f"{where}.source.url: expected a string")
        return Skill(name, "github", path=path, repo="/".join(parts[:2]), subpath="/".join(parts[2:]), sha=sha, url=url)
    raise ProfileError(f"{where}.source.kind: expected 'local' or 'github'")


def _str_list(value, where):
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ProfileError(f"{where}: expected a list of non-empty strings")
    return list(value)


def _hook_entry(raw, i):
    where = f"cursor_hooks.extra[{i}]"
    raw = _object(raw, where, {"event", "position", "command", "matcher", "timeout"})
    if not isinstance(raw.get("event"), str) or not isinstance(raw.get("command"), str):
        raise ProfileError(f"{where}: event and command are required strings")
    if raw.get("position", "last") not in ("first", "last"):
        raise ProfileError(f"{where}.position: expected 'first' or 'last'")
    return raw


def _cursor_hooks(raw):
    raw = _object(raw, "cursor_hooks", {"instructions", "rtk", "code_review_graph", "extra"})
    flags = {}
    for key in ("instructions", "rtk", "code_review_graph"):
        flags[key] = raw.get(key, False)
        if not isinstance(flags[key], bool):
            raise ProfileError(f"cursor_hooks.{key}: expected true or false")
    extra = tuple(_hook_entry(e, i) for i, e in enumerate(raw.get("extra", [])))
    return CursorHooks(extra=extra, **flags)


PLUGIN_ID = re.compile(r"^[^@\s]+@[^@\s]+$")


def _plugins(raw):
    raw = _object(raw, "claude", {"plugins"})
    raw = _object(raw.get("plugins", {}), "claude.plugins", {"marketplaces", "plugins"})
    markets = []
    for i, m in enumerate(raw.get("marketplaces", [])):
        m = _object(m, f"claude.plugins.marketplaces[{i}]", {"name", "source"})
        name, source = m.get("name"), m.get("source")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise ProfileError(f"claude.plugins.marketplaces[{i}].name: expected a plain name")
        if not isinstance(source, str) or not source or source.startswith("-"):
            raise ProfileError(f"claude.plugins.marketplaces[{i}].source: expected owner/repo, a git URL or a path")
        markets.append((name, source))
    entries = []
    for i, e in enumerate(raw.get("plugins", [])):
        e = _object(e, f"claude.plugins.plugins[{i}]", {"name", "enabled"})
        if not isinstance(e.get("name"), str) or not PLUGIN_ID.match(e["name"]) or e["name"].startswith("-"):
            raise ProfileError(f"claude.plugins.plugins[{i}].name: expected name@marketplace")
        if not isinstance(e.get("enabled", True), bool):
            raise ProfileError(f"claude.plugins.plugins[{i}].enabled: expected true or false")
        entries.append((e["name"], e.get("enabled", True)))
    return Plugins(tuple(markets), tuple(entries))


def _install_hints(raw):
    raw = _object(raw, "integrations", {"install_hints"})
    hints = raw.get("install_hints", {})
    if not isinstance(hints, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in hints.items()):
        raise ProfileError("integrations.install_hints: expected an object of binary name to hint text")
    return dict(hints)


def _backup(raw, rd):
    raw = _object(raw, "backup", {"extra", "lean_exclude", "secrets", "export_dir", "with_secrets"})
    b = Backup()
    b.export_dir = rd.opt_path(raw, "export_dir")
    b.with_secrets = raw.get("with_secrets", False)
    if not isinstance(b.with_secrets, bool):
        raise ProfileError("backup.with_secrets: expected true or false")
    for i, item in enumerate(raw.get("extra", [])):
        item = _object(item, f"backup.extra[{i}]", {"path", "exclude"})
        exclude = _str_list(item.get("exclude", []), f"backup.extra[{i}].exclude")
        b.extra.append(BackupExtra(rd.path(item.get("path"), f"backup.extra[{i}].path"), tuple(exclude)))
    b.lean_exclude = _str_list(raw.get("lean_exclude", []), "backup.lean_exclude")
    b.secrets = rd.path_list(raw.get("secrets", []), "backup.secrets")
    return b


def _bot(raw, rd):
    raw = _object(raw, "bot", {"dir", "brief", "policy"})
    folder = rd.path(raw.get("dir"), "bot.dir")
    return Bot(folder, os.path.join(folder, raw.get("brief", "brief.md")), os.path.join(folder, raw.get("policy", "policy.md")))


def _probe(raw, rd):
    raw = _object(raw, "probe", {"questions", "key", "out_dir"})
    return Probe(rd.path(raw.get("questions"), "probe.questions"), rd.opt_path(raw, "key"), rd.opt_path(raw, "out_dir"))


def _check(raw):
    raw = _object(raw, "check", {
        "personal_paths", "personal_files", "required_skills", "stale_patterns", "probe_marker",
        "allow_duplicate_skills",
    })
    c = CheckConfig()
    for key in ("personal_paths", "personal_files", "required_skills", "stale_patterns", "allow_duplicate_skills"):
        setattr(c, key, _str_list(raw.get(key, []), f"check.{key}"))
    for pattern in c.stale_patterns:
        try:
            re.compile(pattern)
        except re.error as e:
            raise ProfileError(f"check.stale_patterns: bad regex {pattern!r}: {e}") from e
    c.probe_marker = raw.get("probe_marker", "")
    if not isinstance(c.probe_marker, str):
        raise ProfileError("check.probe_marker: expected a string")
    return c


def load(file, home):
    base = os.path.dirname(os.path.abspath(file))
    try:
        with open(file) as f:
            raw = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ProfileError(f"cannot read {file}: {e}") from e
    raw = _object(raw, "profile", TOP_KEYS)
    if raw.get("version") != 1:
        raise ProfileError("version: expected 1")
    rd = _Reader(base, home)
    p = Profile(base=base, file=os.path.abspath(file))

    p.harnesses = raw.get("harnesses", list(HARNESSES))
    if not isinstance(p.harnesses, list) or any(h not in HARNESSES for h in p.harnesses):
        raise ProfileError(f"harnesses: expected a list of {HARNESSES}")

    p.instructions = rd.opt_path(raw, "instructions")
    rules = _object(raw.get("rules", {}), "rules", {"dir", "files", "public"})
    p.rules_dir = rd.opt_path(rules, "dir")
    p.rules = rd.path_list(rules.get("files", []), "rules.files")
    p.rules_public = [_skill(r, i, rd, "rules.public", "rules") for i, r in enumerate(rules.get("public", []))]
    p.skills = [_skill(s, i, rd) for i, s in enumerate(raw.get("skills", []))]
    names = [s.name for s in p.skills]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ProfileError(f"skills: duplicate names {dupes}")

    for key in ("commands_dir", "agents_dir", "scripts_dir", "memory_dir", "projects_dir"):
        setattr(p, key, rd.opt_path(raw, key))
    p.code_roots = rd.path_list(raw.get("code_roots", []), "code_roots")
    p.artifacts_exclude = raw.get("artifacts_exclude", [])
    if not isinstance(p.artifacts_exclude, list) or not all(isinstance(n, str) for n in p.artifacts_exclude):
        raise ProfileError("artifacts_exclude: expected a list of repo names")

    if "cursor_hooks" in raw:
        p.cursor_hooks = _cursor_hooks(raw["cursor_hooks"])
    p.cursor_user_rules = rd.opt_path(raw, "cursor_user_rules")
    if "claude" in raw:
        p.claude_plugins = _plugins(raw["claude"])
    p.install_hints = _install_hints(raw.get("integrations", {}))
    p.antigravity_hooks = rd.opt_path(raw, "antigravity_hooks")
    p.codex_config = rd.opt_path(raw, "codex_config")
    p.backup = _backup(raw.get("backup", {}), rd)
    if "bot" in raw:
        p.bot = _bot(raw["bot"], rd)
    p.check = _check(raw.get("check", {}))
    if "probe" in raw:
        p.probe = _probe(raw["probe"], rd)

    for i, item in enumerate(raw.get("links", [])):
        item = _object(item, f"links[{i}]", {"src", "dest"})
        p.links.append(Link(rd.path(item.get("src"), f"links[{i}].src"), rd.path(item.get("dest"), f"links[{i}].dest")))
    return p
