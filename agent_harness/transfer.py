import fnmatch
import getpass
import io
import json
import os
import stat
import subprocess
import tarfile
import time
import zlib
import zipfile
from dataclasses import dataclass, field

from . import tool
from .profile import load

SKIP_NAMES = {".git", ".DS_Store", "node_modules", "__pycache__", ".pytest_cache"}
PROFILE_PREFIX = "profile/"
HOME_PREFIX = "home/"
META = "meta.json"
SECRETS = "secrets.enc"
BACKUP_SUFFIX = ".pre-migrate"


class TransferError(Exception):
    pass


def _skipped(name, is_dir, patterns):
    for pat in patterns:
        if pat.endswith("/"):
            if is_dir and fnmatch.fnmatch(name, pat[:-1]):
                return True
        elif fnmatch.fnmatch(name, pat):
            return True
    return False


def _passphrase(confirm):
    value = os.environ.get("MIGRATE_PASSPHRASE")
    if value:
        return value
    value = getpass.getpass("Passphrase for the secrets: ")
    if confirm and getpass.getpass("Again: ") != value:
        raise TransferError("passphrases differ")
    return value


def _openssl(args, data, passphrase):
    env = {**os.environ, "AGENT_HARNESS_PASS": passphrase}
    cmd = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-pass", "env:AGENT_HARNESS_PASS", *args]
    try:
        out = subprocess.run(cmd, input=data, capture_output=True, env=env, check=True)
    except FileNotFoundError as e:
        raise TransferError("openssl is required for secrets") from e
    except subprocess.CalledProcessError as e:
        raise TransferError("openssl failed (wrong passphrase?)") from e
    return out.stdout


@dataclass
class Plan:
    entries: list = field(default_factory=list)  # (arcname, abs path or None for dirs)
    skipped_links: list = field(default_factory=list)


def _walk(root, arc_root, patterns, plan, prune=None):
    """Adds root's tree to the plan. Links that stay inside root are kept; others are skipped."""
    root_real = os.path.realpath(root)
    for folder, dirs, files in os.walk(root, followlinks=False):
        rel = os.path.relpath(folder, root)
        arc = arc_root if rel == "." else f"{arc_root}/{rel}"
        if rel != ".":
            plan.entries.append((arc + "/", None))
        keep_dirs = []
        for d in sorted(dirs):
            path = os.path.join(folder, d)
            if d in SKIP_NAMES or _skipped(d, True, patterns) or (prune and prune(path, True)):
                continue
            if os.path.islink(path):
                _link(path, f"{arc}/{d}", root_real, plan)
                continue
            keep_dirs.append(d)
        dirs[:] = keep_dirs
        for name in sorted(files):
            path = os.path.join(folder, name)
            if name in SKIP_NAMES or _skipped(name, False, patterns) or (prune and prune(path, False)):
                continue
            if os.path.islink(path):
                _link(path, f"{arc}/{name}", root_real, plan)
            elif os.path.isfile(path):
                plan.entries.append((f"{arc}/{name}", path))


def _link(path, arcname, root_real, plan):
    target = os.readlink(path)
    absolute = os.path.normpath(os.path.join(os.path.dirname(path), target))
    resolved = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(path)), target))
    if not (resolved == root_real or resolved.startswith(root_real + os.sep)):
        plan.skipped_links.append(path)
        return
    rel = target if not os.path.isabs(target) else os.path.relpath(absolute, os.path.dirname(path))
    plan.entries.append((arcname, ("link", rel)))


def _add(zf, arcname, source):
    if source is None:
        zf.writestr(zipfile.ZipInfo(arcname, time.localtime(time.time())[:6]), b"")
    elif isinstance(source, tuple):
        info = zipfile.ZipInfo(arcname, time.localtime(time.time())[:6])
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, source[1])
    else:
        zf.write(source, arcname)


def default_output(export_dir=""):
    desktop = export_dir or os.path.join(os.path.expanduser("~"), "Desktop")
    folder = desktop if os.path.isdir(desktop) else os.path.expanduser("~")
    return os.path.join(folder, f"agent-migration-{time.strftime('%Y-%m-%d')}.zip")


def export(profile_file, home, out, lean=False, with_secrets=False):
    p = load(profile_file, home)
    plan = Plan()
    lean_patterns = p.backup.lean_exclude if lean else []

    def prune(path, is_dir):
        # Lean only drops media and QA folders inside the notes tree.
        if not (lean_patterns and p.projects_dir):
            return False
        inside = path == p.projects_dir or path.startswith(p.projects_dir + os.sep)
        return inside and _skipped(os.path.basename(path), is_dir, lean_patterns)

    _walk(p.base, PROFILE_PREFIX.rstrip("/"), [], plan, prune)
    # Archived or copied secret files (an old settings.json in a backup folder) are still secrets.
    secret_names = sorted({os.path.basename(s) for s in p.backup.secrets})
    for item in p.backup.extra:
        rel = os.path.relpath(item.path, home)
        if rel.startswith(".."):
            raise TransferError(f"backup.extra path is outside HOME: {item.path}")
        if os.path.isdir(item.path):
            _walk(item.path, HOME_PREFIX + rel, list(item.exclude) + secret_names, plan)

    secrets_blob = None
    secret_rels = []
    if with_secrets:
        present = [s for s in p.backup.secrets if os.path.isfile(s)]
        if not present:
            print("no secret files found: backup.secrets is empty or none of them exist")
        else:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                for s in present:
                    rel = os.path.relpath(s, home)
                    if rel.startswith(".."):
                        raise TransferError(f"backup.secrets path is outside HOME: {s}")
                    tar.add(s, arcname=rel, recursive=False)
                    secret_rels.append(rel)
            print(f"Encrypting {len(present)} secret files.")
            secrets_blob = _openssl([], buf.getvalue(), _passphrase(confirm=True))

    profile_rel = os.path.relpath(p.base, home)
    meta = {
        "version": 1,
        "exported": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "lean": lean,
        "secrets": secrets_blob is not None,
        "profile_rel": None if profile_rel.startswith("..") else profile_rel,
        "tool_repo": tool.repo_url(),
        "tool_commit": tool.commit(),
    }
    manifest = [
        f"exported: {meta['exported']}",
        f"agent-harness: {meta['tool_repo'] or 'unknown'} @ {meta['tool_commit'] or 'unknown'}",
        f"secrets: {'encrypted' if secrets_blob else 'not included'}",
        f"lean: {lean}",
        f"files: {sum(1 for _, s in plan.entries if isinstance(s, str))}",
    ]
    if plan.skipped_links:
        manifest.append("links pointing outside the packed folders (not exported):")
        manifest += [f"  {os.path.relpath(x, home) if x.startswith(home) else x}" for x in plan.skipped_links]

    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "bootstrap.sh")) as f:
        bootstrap = f.read().replace("@@REPO@@", meta["tool_repo"] or "")

    out = os.path.abspath(out)
    tmp = out + ".partial"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
        zf.writestr(META, json.dumps(meta, indent=2) + "\n")
        zf.writestr("MANIFEST.txt", "\n".join(manifest) + "\n")
        info = zipfile.ZipInfo("bootstrap.sh", time.localtime(time.time())[:6])
        info.external_attr = 0o755 << 16
        zf.writestr(info, bootstrap)
        if secrets_blob is not None:
            zf.writestr(SECRETS, secrets_blob)
        for arcname, source in plan.entries:
            _add(zf, arcname, source)
    os.replace(tmp, out)
    return out, plan


def _safe_rel(name):
    parts = name.split("/")
    if name.startswith("/") or ".." in parts:
        raise TransferError(f"unsafe path in zip: {name}")
    return os.path.join(*[x for x in parts if x]) if any(parts) else ""


def _crc(path):
    crc = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            crc = zlib.crc32(chunk, crc)
    return crc & 0xFFFFFFFF


def _backup(dest):
    os.replace(dest, dest + BACKUP_SUFFIX)


def _place(zf, info, dest, root, report, only_missing=False):
    mode = info.external_attr >> 16
    if only_missing and not info.is_dir() and os.path.lexists(dest):
        return
    if info.is_dir():
        if (os.path.lexists(dest) and not os.path.isdir(dest)) or os.path.islink(dest):
            _backup(dest)
        os.makedirs(dest, exist_ok=True)
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if stat.S_ISLNK(mode):
        target = zf.read(info).decode()
        resolved = os.path.normpath(os.path.join(os.path.dirname(dest), target))
        if os.path.isabs(target) or not (resolved == root or resolved.startswith(root + os.sep)):
            raise TransferError(f"unsafe link in zip: {info.filename} -> {target}")
        if os.path.islink(dest) and os.readlink(dest) == target:
            return
        if os.path.lexists(dest):
            _backup(dest)
            report.append(dest)
        os.symlink(target, dest)
        return
    if os.path.isfile(dest) and not os.path.islink(dest) and os.path.getsize(dest) == info.file_size and _crc(dest) == info.CRC:
        return
    if os.path.lexists(dest):
        _backup(dest)
        report.append(dest)
    tmp = dest + ".agent-harness-tmp"
    with zf.open(info) as src, open(tmp, "wb") as out:
        while chunk := src.read(1 << 20):
            out.write(chunk)
    os.chmod(tmp, (mode & 0o777) or 0o644)
    os.replace(tmp, dest)


@dataclass
class Restored:
    profile_dir: str
    meta: dict
    manifest: str
    backed_up: list


def read_manifest(zip_path):
    with zipfile.ZipFile(zip_path) as zf:
        return zf.read("MANIFEST.txt").decode()


def import_zip(zip_path, home, profile_dir=None, only_missing=False):
    report = []
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as e:
        raise TransferError(f"cannot read {zip_path}: {e}") from e
    with zf:
        try:
            meta = json.loads(zf.read(META))
        except KeyError as e:
            raise TransferError("not an agent-harness export (no meta.json)") from e
        if profile_dir is None:
            profile_dir = os.path.join(home, meta.get("profile_rel") or ".agent-profile")
        profile_dir = os.path.abspath(profile_dir)
        home_root = os.path.abspath(home)
        for info in zf.infolist():
            name = info.filename
            if name.startswith(PROFILE_PREFIX):
                rel = _safe_rel(name[len(PROFILE_PREFIX):])
                _place(zf, info, os.path.join(profile_dir, rel), profile_dir, report, only_missing)
            elif name.startswith(HOME_PREFIX):
                rel = _safe_rel(name[len(HOME_PREFIX):])
                _place(zf, info, os.path.join(home_root, rel), home_root, report, only_missing)
        if SECRETS in zf.namelist():
            _restore_secrets(zf.read(SECRETS), home_root, report)
        manifest = zf.read("MANIFEST.txt").decode()
    return Restored(profile_dir, meta, manifest, report)


def _restore_secrets(blob, home, report):
    data = _openssl(["-d"], blob, _passphrase(confirm=False))
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            dest = os.path.join(home, _safe_rel(member.name))
            content = tar.extractfile(member).read()
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.lexists(dest):
                with open(dest, "rb") as f:
                    if f.read() == content:
                        continue
                os.replace(dest, dest + BACKUP_SUFFIX)
                report.append(dest)
            with open(dest, "wb") as out:
                out.write(content)
            os.chmod(dest, 0o600)
