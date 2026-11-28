#!/usr/bin/env python3
"""Fails when tracked files or commit messages hold personal or secret-looking data.

Generic shapes are built in. Personal terms (names, employer) are never written in this repo: they come from an
untracked patterns file, one regex or literal per line, found via --patterns, $AGENT_HARNESS_PRIVACY_PATTERNS or
<profile>/privacy-patterns.txt. A line containing `privacy-lint: allow` is skipped.
"""
import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOW_MARK = "privacy-lint: allow"
PLACEHOLDER_USERS = {"example", "you", "user", "username", "name", "me", "foo", "alice", "bob", "runner", "test", "shared"}
EMAIL_OK_DOMAINS = ("example.com", "example.org", "example.net", "invalid", "users.noreply.github.com", "noreply.github.com")
EMAIL_OK_ADDRESSES = {"noreply@anthropic.com", "cursoragent@cursor.com"}
TICKET_OK_PREFIXES = {"UTF", "SHA", "ISO", "AES", "RFC", "CVE", "PEP", "SSL", "TLS", "GPT", "HTTP", "ABC", "PROJ", "TICKET", "KEY", "TEST", "FOO", "PREFIX", "EXAMPLE", "DEMO"}
HOME_PATH = re.compile(r"/(?:Users|home)/([A-Za-z0-9._-]+)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
SERVICE_URL = re.compile(r"https?://[\w.-]*(?:slack\.com|atlassian\.net|notion\.so|notion\.site)\b", re.I)
SLACK_ID = re.compile(r"\b[CDGTUW](?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{8,10}\b")
TICKET = re.compile(r"\b([A-Z]{2}[A-Z0-9]{0,8})-\d{1,6}\b")
TOKENS = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9_-]{20,}"
    r"|AKIA[0-9A-Z]{16}|glpat-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".zip", ".pdf", ".mp4", ".mov")


def generic_findings(line):
    for m in HOME_PATH.finditer(line):
        if m.group(1).lower() not in PLACEHOLDER_USERS:
            yield "home path", m.group(0)
    for m in EMAIL.finditer(line):
        domain = m.group(1).lower()
        if m.group(0).lower() not in EMAIL_OK_ADDRESSES and not domain.endswith(EMAIL_OK_DOMAINS) and not m.group(0).startswith("git@"):
            yield "email", m.group(0)
    for m in SERVICE_URL.finditer(line):
        yield "Slack, Jira or Notion URL", m.group(0)
    for m in SLACK_ID.finditer(line):
        yield "Slack-style ID", m.group(0)
    for m in TICKET.finditer(line):
        if m.group(1) not in TICKET_OK_PREFIXES:
            yield "ticket key", m.group(0)
    for m in TOKENS.finditer(line):
        yield "token", m.group(0)[:12] + "..."


def load_patterns(path):
    patterns = []
    with open(path) as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#"):
                try:
                    patterns.append(re.compile(line, re.I))
                except re.error:
                    patterns.append(re.compile(re.escape(line), re.I))
    return patterns


def scan_text(label, text, patterns):
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        if ALLOW_MARK in line:
            continue
        hits += [(label, n, kind, value) for kind, value in generic_findings(line)]
        hits += [(label, n, "private pattern", m.group(0)) for rx in patterns for m in rx.finditer(line)]
    return hits


def git(*args, cwd=ROOT):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout


def tracked_files(root):
    names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root).split("\0")
    return [n for n in names if n and not n.endswith(SKIP_SUFFIXES)]


def scan_repo(root, patterns, history=True):
    hits = []
    for name in tracked_files(root):
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, errors="replace") as f:
                hits += scan_text(name, f.read(), patterns)
        except OSError:
            continue
    if history:
        try:
            log = git("log", "--format=%H%x00%B%x01", cwd=root)
        except subprocess.CalledProcessError:
            log = ""
        for entry in filter(None, log.split("\x01")):
            sha, _, body = entry.strip().partition("\0")
            hits += scan_text(f"commit {sha[:7]}", body, patterns)
    return hits


def patterns_path(arg):
    for candidate in (arg, os.environ.get("AGENT_HARNESS_PRIVACY_PATTERNS"), os.path.expanduser("~/.agent-profile/privacy-patterns.txt")):
        if candidate and os.path.isfile(os.path.expanduser(candidate)):
            return os.path.expanduser(candidate)
    return ""


HOOK = """#!/bin/sh
exec python3 "{lint}" --root "{root}" --patterns "{patterns}"
"""


def install_pre_push(root, patterns):
    hook = os.path.join(git("rev-parse", "--git-path", "hooks", cwd=root).strip())
    hook = hook if os.path.isabs(hook) else os.path.join(root, hook)
    os.makedirs(hook, exist_ok=True)
    path = os.path.join(hook, "pre-push")
    with open(path, "w") as f:
        f.write(HOOK.format(lint=os.path.abspath(__file__), root=root, patterns=patterns))
    os.chmod(path, 0o755)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=ROOT, help="git checkout to scan (default: this repo)")
    ap.add_argument("--patterns", help="private patterns file (default: $AGENT_HARNESS_PRIVACY_PATTERNS, then ~/.agent-profile/privacy-patterns.txt)")
    ap.add_argument("--no-history", action="store_true", help="skip commit messages")
    ap.add_argument("--install-pre-push", action="store_true", help="install a local pre-push hook that runs this lint with --patterns")
    args = ap.parse_args(argv)
    patterns_file = patterns_path(args.patterns)
    if args.install_pre_push:
        if not patterns_file:
            print("no private patterns file found: pass --patterns FILE first", file=sys.stderr)
            return 2
        print(f"installed {install_pre_push(os.path.abspath(args.root), os.path.abspath(patterns_file))}")
        return 0
    if not patterns_file:
        print("note: no private patterns file; checking generic shapes only", file=sys.stderr)
    hits = scan_repo(os.path.abspath(args.root), load_patterns(patterns_file) if patterns_file else [], not args.no_history)
    for label, n, kind, value in hits:
        print(f"{label}:{n}: {kind}: {value}")
    print(f"privacy lint: {len(hits)} finding(s)" + (f" (private patterns: {patterns_file})" if patterns_file else " (generic only)"))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
