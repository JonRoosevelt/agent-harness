import glob
import os
import shutil

from .fetch import FetchError, Remote

IGNORE = shutil.ignore_patterns(".git", "node_modules", ".DS_Store")


def remote_of(s):
    return Remote(s.repo, url=s.url)


def copy_from(checkout, subpath, dest, license_dest=""):
    src = os.path.join(checkout.root, subpath) if subpath else checkout.root
    if not os.path.exists(src):
        raise FetchError(f"{subpath or 'repository root'} not found in the checkout")
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.isdir(src):
        shutil.copytree(src, dest, ignore=IGNORE)
    else:
        shutil.copy2(src, dest)
    if license_dest:
        for lic in sorted(glob.glob(os.path.join(checkout.root, "LICENSE*"))):
            shutil.copy2(lic, license_dest)
            break


def license_path(path):
    return os.path.splitext(path)[0] + ".LICENSE"


def ensure(p, lk, fetcher):
    wanted = [(s, False) for s in p.skills if s.kind == "github"] + [(r, True) for r in p.rules_public]
    for s, is_rule in wanted:
        if os.path.exists(s.path):
            continue
        if lk.dry_run:
            lk.record("fetch", s.path, f"{s.repo}/{s.subpath}@{s.sha[:7]}".replace("//", "/"))
            lk.plan(s.path)
            continue
        try:
            co = fetcher.checkout(remote_of(s), s.sha)
            copy_from(co, s.subpath, s.path, license_path(s.path) if is_rule else "")
        except FetchError as e:
            lk.record("missing", s.path, f"fetch failed: {e}")
            continue
        lk.record("fetch", s.path, f"{s.repo}@{s.sha[:7]}")
