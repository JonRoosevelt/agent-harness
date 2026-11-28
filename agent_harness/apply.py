from . import hub
from .adapters import antigravity, artifacts, claude, codex, cursor
from .env import Env
from .links import Linker
from .profile import load

ADAPTERS = {"claude": claude, "cursor": cursor, "codex": codex, "antigravity": antigravity}


def run(profile_file, home, dry_run=False):
    profile = load(profile_file, home)
    lk = Linker(dry_run)
    env = Env(home, lk)
    hub.apply(profile, env)
    for name in profile.harnesses:
        ADAPTERS[name].apply(profile, env)
    artifacts.apply(profile, env)
    for link in profile.links:
        lk.link(link.src, link.dest)
    return lk
