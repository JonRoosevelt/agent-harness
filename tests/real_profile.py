"""Proves the wizard can express a real, hand-written profile.

Runs `setup --answers` non-interactively into a throwaway HOME and profile folder, with the profile's
AGENTS.md copied in as `instructions_file`, then compares the generated profile.json with the real one.

  python3 tests/real_profile.py --profile ~/.agent-profile --answers ~/.agent-profile/answers.json

Prints the fields only `profile_extra` can express (no question covers them), then exits 1 unless the
result equals the real profile.json. Nothing outside the temp folder is touched; apply is not run.
"""
import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from argparse import Namespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from agent_harness.setup import run_setup  # noqa: E402


def differing_paths(generated, real, prefix=""):
    if isinstance(generated, dict) and isinstance(real, dict):
        out = []
        for key in sorted(set(generated) | set(real)):
            out += differing_paths(generated.get(key), real.get(key), f"{prefix}{key}.")
        return out
    return [] if generated == real else [prefix.rstrip(".")]


def generate(answers, instructions_copy, tmp, name):
    home = os.path.join(tmp, name, "home")
    os.makedirs(home)
    answers = {**answers, "instructions_file": instructions_copy}
    answers_file = os.path.join(tmp, f"{name}.json")
    with open(answers_file, "w") as f:
        json.dump(answers, f)
    args = Namespace(profile="~/.agent-profile", answers=answers_file, edit=None, import_source=None, force=False, no_apply=True)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = run_setup(args, home, which=lambda _name: None)
    if code:
        raise SystemExit(f"setup failed:\n{out.getvalue()}")
    with open(os.path.join(home, ".agent-profile", "profile.json")) as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--answers", required=True)
    args = ap.parse_args()
    profile_dir = os.path.expanduser(args.profile)
    with open(os.path.join(profile_dir, "profile.json")) as f:
        real = json.load(f)
    with open(os.path.expanduser(args.answers)) as f:
        answers = json.load(f)
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "AGENTS.md")
        shutil.copy2(os.path.join(profile_dir, real["instructions"]), copy)
        questions_only = {k: v for k, v in answers.items() if k != "profile_extra"}
        gaps = differing_paths(generate(questions_only, copy, tmp, "questions"), real)
        full = generate(answers, copy, tmp, "full")
    print("Fields no question covers (carried by profile_extra):")
    for path in gaps:
        print(f"  {path}")
    left = differing_paths(full, real)
    if left:
        print("Still different with profile_extra:", ", ".join(left))
        return 1
    print("Generated profile.json equals the real one.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
