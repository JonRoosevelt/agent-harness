from . import hub, vendor
from .adapters import antigravity, artifacts, claude, codex, cursor
from .env import Env
from .fetch import GitFetcher
from .links import Linker
from .profile import load

ADAPTERS = {"claude": claude, "cursor": cursor, "codex": codex, "antigravity": antigravity}


def run(profile_file, home, dry_run=False, fetcher=None):
    profile = load(profile_file, home)
    lk = Linker(dry_run)
    env = Env(home, lk)
    own = fetcher is None
    fetcher = fetcher or GitFetcher()
    try:
        vendor.ensure(profile, lk, fetcher)
    finally:
        if own:
            fetcher.close()
    hub.apply(profile, env)
    for name in profile.harnesses:
        ADAPTERS[name].apply(profile, env)
    artifacts.apply(profile, env)
    for link in profile.links:
        lk.link(link.src, link.dest)
    return lk
