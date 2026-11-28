import json
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field


@dataclass
class Plan:
    cli: bool
    add: list = field(default_factory=list)
    install: list = field(default_factory=list)
    enable: list = field(default_factory=list)
    unknown: list = field(default_factory=list)

    @property
    def empty(self):
        return not (self.add or self.install or self.enable)


def from_settings(home):
    """Reads only enabledPlugins and extraKnownMarketplaces; every other key of the file stays unread."""
    try:
        with open(home + "/.claude/settings.json") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return [], []
    if not isinstance(data, dict):
        return [], []
    markets = []
    known = data.get("extraKnownMarketplaces")
    for name, spec in (known.items() if isinstance(known, dict) else []):
        src = spec.get("source") if isinstance(spec, dict) else None
        value = src.get("repo") or src.get("url") or src.get("path") if isinstance(src, dict) else None
        if isinstance(value, str) and value:
            markets.append({"name": name, "source": value})
    enabled = data.get("enabledPlugins")
    entries = [{"name": n, "enabled": bool(v)} for n, v in (enabled.items() if isinstance(enabled, dict) else []) if "@" in n]
    return markets, entries


def _listing(args):
    done = subprocess.run(["claude", "plugin", *args, "--json"], capture_output=True, text=True, timeout=60)
    data = json.loads(done.stdout)
    if done.returncode or not isinstance(data, list):
        raise ValueError("unexpected output")
    return data


def plan(cfg, which=shutil.which):
    """What is missing for the enabled plugins; with no claude CLI everything enabled counts as missing."""
    sources = dict(cfg.marketplaces)
    out = Plan(cli=bool(which("claude")))
    installed, markets = {}, set()
    if out.cli:
        try:
            installed = {p["id"]: p.get("enabled", False) for p in _listing(["list"])}
            markets = {m["name"] for m in _listing(["marketplace", "list"])}
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            out.cli = False
    for name, on in cfg.plugins:
        if not on or installed.get(name):
            continue
        market = name.split("@", 1)[1]
        known = market in markets or market in (m for m, _ in out.add)
        if not known and market in sources:
            out.add.append((market, sources[market]))
        elif not known and market not in out.unknown:
            out.unknown.append(market)
        (out.enable if name in installed else out.install).append(name)
    return out


def lines(pl):
    out = [f"claude plugin marketplace add {shlex.quote(src)}" for _, src in pl.add]
    out += [f"claude plugin install {shlex.quote(n)}" for n in pl.install]
    out += [f"claude plugin enable {shlex.quote(n)}" for n in pl.enable]
    return out


def install(pl):
    """Runs the planned commands; returns (line, ok, detail) per command."""
    results = []
    for line in lines(pl):
        done = subprocess.run(shlex.split(line), capture_output=True, text=True, timeout=300)
        detail = (done.stderr or done.stdout).strip().splitlines()
        results.append((line, done.returncode == 0, detail[-1] if detail else ""))
    return results
