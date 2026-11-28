import argparse
import os
import sys

from .apply import run
from .profile import ProfileError

STUBS = ("setup", "check", "export", "import", "probe")
DEFAULT_PROFILE = "~/.agent-profile"


def _profile_file(arg):
    path = os.path.expanduser(arg)
    return os.path.join(path, "profile.json") if os.path.isdir(path) else path


def _short(text, home):
    return text.replace(home, "~") if home else text


def cmd_apply(args):
    home = os.path.expanduser("~")
    try:
        lk = run(_profile_file(args.profile), home, args.dry_run)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    for a in lk.actions:
        if a.status == "ok" and not args.verbose:
            continue
        print(f"{a.status:<8}{_short(a.dest, home)} {_short(a.detail, home)}".rstrip())
    counts = ", ".join(f"{n} {s}" for s, n in sorted(lk.summary().items())) or "nothing to do"
    print(("dry run, nothing written: " if args.dry_run else "") + counts)
    return 1 if lk.failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-harness")
    sub = parser.add_subparsers(dest="command", required=True)
    ap = sub.add_parser("apply", help="link the profile into ~/.agents and every enabled harness")
    ap.add_argument("--profile", default=DEFAULT_PROFILE, help="profile folder or profile.json")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    ap.add_argument("-v", "--verbose", action="store_true", help="also list links already in place")
    for name in STUBS:
        sub.add_parser(name, help="not implemented yet")
    args = parser.parse_args(argv)
    if args.command == "apply":
        return cmd_apply(args)
    print(f"{args.command}: not implemented yet", file=sys.stderr)
    return 2
