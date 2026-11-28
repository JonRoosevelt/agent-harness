import json
import os
import re
from dataclasses import dataclass, field

HARNESSES = ("claude", "cursor", "codex", "antigravity")
TOP_KEYS = {
    "version", "harnesses", "instructions", "rules", "skills", "commands_dir", "agents_dir",
    "scripts_dir", "memory_dir", "projects_dir", "code_roots", "artifacts_exclude", "cursor_hooks",
    "links",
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

    def hub_dest(self, hub):
        return os.path.join(hub, "skills", self.name)

    def source(self, hub):
        return self.path if self.kind == "local" else self.hub_dest(hub)


@dataclass(frozen=True)
class Link:
    src: str
    dest: str


@dataclass
class Profile:
    harnesses: list = field(default_factory=list)
    instructions: str = ""
    rules_dir: str = ""
    rules: list = field(default_factory=list)
    skills: list = field(default_factory=list)
    commands_dir: str = ""
    agents_dir: str = ""
    scripts_dir: str = ""
    memory_dir: str = ""
    projects_dir: str = ""
    code_roots: list = field(default_factory=list)
    artifacts_exclude: list = field(default_factory=list)
    cursor_hooks_dir: str = ""
    cursor_hooks_config: str = ""
    links: list = field(default_factory=list)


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


def _skill(raw, i, rd):
    where = f"skills[{i}]"
    raw = _object(raw, where, {"name", "source"})
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise ProfileError(f"{where}.name: expected a plain folder name")
    src = _object(raw.get("source"), f"{where}.source", {"kind", "path", "repo", "sha"})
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
        path = rd.path(src["path"], f"{where}.source.path") if src.get("path") else ""
        return Skill(name, "github", path=path, repo="/".join(parts[:2]), subpath="/".join(parts[2:]), sha=sha)
    raise ProfileError(f"{where}.source.kind: expected 'local' or 'github'")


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
    p = Profile()

    p.harnesses = raw.get("harnesses", list(HARNESSES))
    if not isinstance(p.harnesses, list) or any(h not in HARNESSES for h in p.harnesses):
        raise ProfileError(f"harnesses: expected a list of {HARNESSES}")

    p.instructions = rd.opt_path(raw, "instructions")
    rules = _object(raw.get("rules", {}), "rules", {"dir", "files"})
    p.rules_dir = rd.opt_path(rules, "dir")
    p.rules = rd.path_list(rules.get("files", []), "rules.files")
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

    hooks = _object(raw.get("cursor_hooks", {}), "cursor_hooks", {"dir", "config"})
    p.cursor_hooks_dir = rd.opt_path(hooks, "dir")
    p.cursor_hooks_config = rd.opt_path(hooks, "config")

    for i, item in enumerate(raw.get("links", [])):
        item = _object(item, f"links[{i}]", {"src", "dest"})
        p.links.append(Link(rd.path(item.get("src"), f"links[{i}].src"), rd.path(item.get("dest"), f"links[{i}].dest")))
    return p
