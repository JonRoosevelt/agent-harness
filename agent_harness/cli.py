import argparse
import os
import sys

from . import check as check_mod
from . import probe as probe_mod
from . import plugins, transfer
from .adapters import artifacts
from .apply import run
from .env import Env
from .finish import apply_check_report, plugin_plan, plugin_steps, print_apply, print_check, profile_file_of, short
from .links import Linker
from .profile import ProfileError, load
from .answers import SECTIONS
from .setup import run_setup

DEFAULT_PROFILE = "~/.agent-profile"


def cmd_apply(args):
    home = os.path.expanduser("~")
    try:
        lk = run(profile_file_of(args.profile), home, args.dry_run)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    print_apply(lk, home, args.dry_run, args.verbose)
    plugins_failed = plugin_install(args, home)
    return 1 if lk.failed or plugins_failed else 0


def plugin_install(args, home):
    pl = plugin_plan(load(profile_file_of(args.profile), home))
    if not pl:
        return False
    if not args.install_plugins or not pl.cli:
        print()
        for step in plugin_steps(pl):
            print(step)
        return False
    if args.dry_run:
        print("\nwould run:")
        print("\n".join("  " + ln for ln in plugins.lines(pl)))
        return False
    print()
    results = plugins.install(pl)
    for line, ok, detail in results:
        print(f"{'ok' if ok else 'failed':<8}{line}" + ("" if ok or not detail else f" ({detail})"))
    return not all(ok for _, ok, _ in results)


def cmd_check(args):
    home = os.path.expanduser("~")
    try:
        results = check_mod.run(profile_file_of(args.profile), home)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    return 1 if print_check(results, home) else 0


def cmd_refresh(args):
    home = os.path.expanduser("~")
    try:
        p = load(profile_file_of(args.profile), home)
    except ProfileError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    lk = Linker(False)
    artifacts.refresh(p, Env(home, lk), [os.path.abspath(c) for c in args.checkouts])
    if args.verbose:
        print_apply(lk, home, False, False)
    return 0


def cmd_export(args):
    home = os.path.expanduser("~")
    try:
        p = load(profile_file_of(args.profile), home)
        out = args.output or transfer.default_output(p.backup.export_dir)
        with_secrets = (args.with_secrets or p.backup.with_secrets) and not args.no_secrets
        out, plan = transfer.export(profile_file_of(args.profile), home, out, args.lean, with_secrets)
    except (ProfileError, transfer.TransferError) as e:
        print(f"export failed: {e}", file=sys.stderr)
        return 2
    print(f"Wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
    for link in plan.skipped_links:
        print(f"skipped link leaving the packed folders: {short(link, home)}")
    print("On the new machine: unzip bootstrap.sh from it and run ./bootstrap.sh <zip>")
    return 0


def cmd_import(args):
    home = os.path.expanduser("~")
    try:
        profile_dir = os.path.expanduser(args.profile) if args.profile else None
        if args.notes and not os.path.isfile(os.path.join(profile_dir or os.path.join(home, ".agent-profile"), "profile.json")):
            raise transfer.TransferError("--notes needs the profile in place first: run setup --import <git URL>, or pass --profile")
        restored = transfer.import_zip(args.zip, home, profile_dir, only_missing=args.notes)
    except transfer.TransferError as e:
        print(f"import failed: {e}", file=sys.stderr)
        return 2
    print(restored.manifest)
    print(f"Restored the profile into {short(restored.profile_dir, home)}")
    for path in restored.backed_up:
        print(f"kept existing {short(path, home)} as {os.path.basename(path)}{transfer.BACKUP_SUFFIX}")
    return apply_check_report(os.path.join(restored.profile_dir, "profile.json"), home)


def cmd_setup(args):
    return run_setup(args, os.path.expanduser("~"))


def cmd_probe(args):
    home = os.path.expanduser("~")
    try:
        p = load(profile_file_of(args.profile), home)
        saved, skipped, note = probe_mod.run(
            p, os.path.abspath(os.path.expanduser(args.checkout)), args.harness.split(",") if args.harness else None,
            os.path.expanduser(args.out) if args.out else "", args.timeout, args.dry_run, home=home)
    except (ProfileError, probe_mod.ProbeError) as e:
        print(f"probe failed: {e}", file=sys.stderr)
        return 2
    for name, detail in saved:
        print(f"{name}: {short(detail, home)}")
    for line in skipped:
        print(f"skipped {line}")
    if note:
        print(note)
    return 0 if saved else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_profile(parser):
        parser.add_argument("--profile", default=DEFAULT_PROFILE, help="profile folder or profile.json")
        return parser

    ap = with_profile(sub.add_parser("apply", help="link the profile into ~/.agents and every enabled harness"))
    ap.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    ap.add_argument("--install-plugins", action="store_true", help="also run the claude plugin commands for missing enabled plugins")
    ap.add_argument("-v", "--verbose", action="store_true", help="also list links already in place")
    with_profile(sub.add_parser("check", help="verify the wiring; exit 1 on any FAIL"))
    rf = with_profile(sub.add_parser("refresh", help="link .artifacts into the given checkouts (session start hook)"))
    rf.add_argument("checkouts", nargs="*")
    rf.add_argument("-v", "--verbose", action="store_true")
    ex = with_profile(sub.add_parser("export", help="pack the profile (and optionally secrets) into one zip"))
    ex.add_argument("output", nargs="?", help="zip path (default: ~/Desktop/agent-migration-<date>.zip)")
    ex.add_argument("--lean", action="store_true", help="skip the media and QA folders listed in backup.lean_exclude")
    ex.add_argument("--with-secrets", action="store_true", help="add backup.secrets, encrypted with a passphrase")
    ex.add_argument("--no-secrets", action="store_true", help="leave secrets out even when backup.with_secrets is set")
    im = sub.add_parser("import", help="restore an export into HOME, then apply and check")
    im.add_argument("zip")
    im.add_argument("--profile", help="where to restore the profile (default: where it was exported from)")
    im.add_argument("--notes", action="store_true", help="the profile came from git: restore only what is missing from the zip (project notes, machine-local files), never replace a file")
    st = with_profile(sub.add_parser("setup", help="ask the questions and generate the profile (or import an existing one)"))
    st.add_argument("--answers", help="answers file (JSON; // comments allowed): skip the questions")
    st.add_argument("--answers-template", nargs="?", const="agent-harness-answers.jsonc", metavar="FILE", help="write a commented answers file (default agent-harness-answers.jsonc) to edit, then run setup --answers FILE")
    st.add_argument("--edit", metavar="SECTION", help="re-ask one section: " + ", ".join(SECTIONS))
    st.add_argument("--import", dest="import_source", metavar="SOURCE", help="existing profile: migration zip, folder or git URL")
    st.add_argument("--plain", action="store_true", help="line prompts even when the optional TUI (pip install 'agent-harness[tui]') is available")
    st.add_argument("--force", action="store_true", help="write into a profile folder that is not empty, or over an existing --answers-template file")
    st.add_argument("--no-apply", action="store_true", help="write the profile, do not apply or check")
    pr = with_profile(sub.add_parser("probe", help="run the profile's probe questions through the available agent CLIs"))
    pr.add_argument("--checkout", required=True, help="repository the CLIs start in")
    pr.add_argument("--harness", help="comma-separated: claude, cursor (default: both)")
    pr.add_argument("--out", help="where to save the answers (default: probe.out_dir or <profile>/probe-runs)")
    pr.add_argument("--timeout", type=int, default=300)
    pr.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    handlers = {"apply": cmd_apply, "check": cmd_check, "refresh": cmd_refresh, "export": cmd_export, "import": cmd_import,
                "setup": cmd_setup, "probe": cmd_probe}
    return handlers[args.command](args)
