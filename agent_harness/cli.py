import argparse
import os
import sys

from . import check as check_mod
from . import transfer
from .adapters import artifacts
from .apply import ADAPTERS, run
from .env import Env
from .links import Linker
from .profile import ProfileError, load

STUBS = ("setup", "probe")
DEFAULT_PROFILE = "~/.agent-profile"


def _profile_file(arg):
    path = os.path.expanduser(arg)
    return os.path.join(path, "profile.json") if os.path.isdir(path) else path


def _short(text, home):
    return text.replace(home, "~") if home else text


def _print_apply(lk, home, dry_run, verbose):
    for a in lk.actions:
        if a.status == "ok" and not verbose:
            continue
        print(f"{a.status:<8}{_short(a.dest, home)} {_short(a.detail, home)}".rstrip())
    counts = ", ".join(f"{n} {s}" for s, n in sorted(lk.summary().items())) or "nothing to do"
    print(("dry run, nothing written: " if dry_run else "") + counts)


def _print_check(results, home):
    for r in results:
        print(_short(check_mod.format_result(r), home))
    fails = check_mod.failed(results)
    print()
    print("All checks passed." if not fails else f"{fails} check(s) failed.")
    return fails


def cmd_apply(args):
    home = os.path.expanduser("~")
    try:
        lk = run(_profile_file(args.profile), home, args.dry_run)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    _print_apply(lk, home, args.dry_run, args.verbose)
    return 1 if lk.failed else 0


def cmd_check(args):
    home = os.path.expanduser("~")
    try:
        results = check_mod.run(_profile_file(args.profile), home)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    return 1 if _print_check(results, home) else 0


def cmd_refresh(args):
    home = os.path.expanduser("~")
    try:
        p = load(_profile_file(args.profile), home)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    lk = Linker(False)
    artifacts.refresh(p, Env(home, lk), [os.path.abspath(c) for c in args.checkouts])
    if args.verbose:
        _print_apply(lk, home, False, False)
    return 0


def cmd_export(args):
    home = os.path.expanduser("~")
    out = args.output or transfer.default_output()
    try:
        out, plan = transfer.export(_profile_file(args.profile), home, out, args.lean, args.with_secrets)
    except (ProfileError, transfer.TransferError) as e:
        print(f"export failed: {e}", file=sys.stderr)
        return 2
    print(f"Wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
    for link in plan.skipped_links:
        print(f"skipped link leaving the packed folders: {_short(link, home)}")
    print("On the new machine: unzip bootstrap.sh from it and run ./bootstrap.sh <zip>")
    return 0


def _manual_steps(p, env):
    steps = []
    for name in p.harnesses:
        steps += ADAPTERS[name].manual_steps(p, env)
    if p.code_roots:
        roots = ", ".join(_short(r, env.home) for r in p.code_roots)
        steps.append(f"Clone your repos under {roots}, then rerun `agent-harness apply`: it links .artifacts and Claude's project memory per repo.")
    if p.bot:
        steps.append(f"Reinstall the bot app; its profile folder was restored to {_short(p.bot.dir, env.home)}. Without --with-secrets, redo its tokens.")
    steps.append("Skills with their own dependencies (node_modules) need their install step rerun.")
    return steps


def cmd_import(args):
    home = os.path.expanduser("~")
    try:
        restored = transfer.import_zip(args.zip, home, os.path.expanduser(args.profile) if args.profile else None)
    except transfer.TransferError as e:
        print(f"import failed: {e}", file=sys.stderr)
        return 2
    print(restored.manifest)
    print(f"Restored the profile into {_short(restored.profile_dir, home)}")
    for path in restored.backed_up:
        print(f"kept existing {_short(path, home)} as {os.path.basename(path)}{transfer.BACKUP_SUFFIX}")
    profile_file = os.path.join(restored.profile_dir, "profile.json")
    try:
        p = load(profile_file, home)
        lk = run(profile_file, home)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    print()
    _print_apply(lk, home, False, False)
    print()
    fails = _print_check(check_mod.run(profile_file, home), home)
    print("\nManual steps left:")
    for i, step in enumerate(_manual_steps(p, Env(home, lk)), 1):
        print(f"{i}. {step}")
    return 1 if fails or lk.failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_profile(parser):
        parser.add_argument("--profile", default=DEFAULT_PROFILE, help="profile folder or profile.json")
        return parser

    ap = with_profile(sub.add_parser("apply", help="link the profile into ~/.agents and every enabled harness"))
    ap.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    ap.add_argument("-v", "--verbose", action="store_true", help="also list links already in place")
    with_profile(sub.add_parser("check", help="verify the wiring; exit 1 on any FAIL"))
    rf = with_profile(sub.add_parser("refresh", help="link .artifacts into the given checkouts (session start hook)"))
    rf.add_argument("checkouts", nargs="*")
    rf.add_argument("-v", "--verbose", action="store_true")
    ex = with_profile(sub.add_parser("export", help="pack the profile (and optionally secrets) into one zip"))
    ex.add_argument("output", nargs="?", help="zip path (default: ~/Desktop/agent-migration-<date>.zip)")
    ex.add_argument("--lean", action="store_true", help="skip the media and QA folders listed in backup.lean_exclude")
    ex.add_argument("--with-secrets", action="store_true", help="add backup.secrets, encrypted with a passphrase")
    im = sub.add_parser("import", help="restore an export into HOME, then apply and check")
    im.add_argument("zip")
    im.add_argument("--profile", help="where to restore the profile (default: where it was exported from)")
    for name in STUBS:
        sub.add_parser(name, help="not implemented yet")
    args = parser.parse_args(argv)
    handler = {"apply": cmd_apply, "check": cmd_check, "refresh": cmd_refresh, "export": cmd_export, "import": cmd_import}.get(args.command)
    if handler:
        return handler(args)
    print(f"{args.command}: not implemented yet", file=sys.stderr)
    return 2
