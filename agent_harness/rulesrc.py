import json
import os
import shutil

from . import vendor
from .fetch import FetchError, Remote, parse_remote
from .skillsrc import SkillError

KNOWN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "known_rules.json")
RULE_SUFFIXES = (".mdc", ".md")


def known():
    with open(KNOWN_FILE) as f:
        return json.load(f)


def _public(name, remote, path_in_repo, ctx_fetcher, profile_dir, sha=""):
    file_name = name if name.endswith(RULE_SUFFIXES) else name + os.path.splitext(path_in_repo)[1]
    dest = os.path.join(profile_dir, "rules", file_name)
    try:
        co = ctx_fetcher.checkout(remote, sha)
        vendor.copy_from(co, path_in_repo, dest, vendor.license_path(dest))
    except FetchError as e:
        raise SkillError(f"cannot fetch rule {name}: {e}") from e
    repo = f"{remote.repo}/{path_in_repo}"
    source = {"kind": "github", "repo": repo, "sha": co.sha, "path": os.path.join("rules", file_name)}
    if remote.url:
        source["url"] = remote.url
    return {"file": os.path.join("rules", file_name), "public": {"name": os.path.splitext(file_name)[0], "source": source}}


def resolve_rule(spec, home, fetcher, profile_dir):
    if spec in known():
        info = known()[spec]
        return _public(spec, Remote(info["repo"]), info["path"], fetcher, profile_dir, info.get("sha", ""))
    path = os.path.expanduser(spec.replace("~", home, 1)) if spec.startswith("~") else spec
    if os.path.isfile(path):
        dest = os.path.join(profile_dir, "rules", os.path.basename(path))
        if os.path.abspath(path) != os.path.abspath(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(path, dest)
        return {"file": os.path.join("rules", os.path.basename(path))}
    remote = parse_remote(spec)
    if remote and remote.subpath.endswith(RULE_SUFFIXES):
        return _public(os.path.basename(remote.subpath), Remote(remote.repo, remote.url, ref=remote.ref), remote.subpath, fetcher, profile_dir)
    raise SkillError(f"rule {spec!r} is not a known name ({', '.join(known())}), a local file or owner/repo/path/to/file.mdc")


def understood(spec, home):
    if spec in known():
        return True
    path = os.path.expanduser(spec.replace("~", home, 1)) if spec.startswith("~") else spec
    if os.path.isfile(path):
        return True
    remote = parse_remote(spec)
    return bool(remote and remote.subpath.endswith(RULE_SUFFIXES))
