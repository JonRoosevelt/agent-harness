# agent-harness

One hub (`~/.agents`) wired into every coding-agent harness (Claude Code, Cursor, Codex, Antigravity),
generated from a private profile. This repo holds the tooling only; rules, skills, memory and notes live
in your profile (see [docs/profile-schema.md](docs/profile-schema.md)).

![How it works: you edit ~/.agent-profile, agent-harness apply generates ~/.agents, every tool reads it](docs/how-it-works.png)

## Install

```
pipx install "agent-harness[tui] @ git+https://github.com/JonRoosevelt/agent-harness"   # TUI menus
pipx install "git+https://github.com/JonRoosevelt/agent-harness"                       # stdlib only
```

From a clone: `pipx install --editable '.[tui]'`. Without pipx, run `bin/agent-harness` from the clone with any Python 3.9+.

## Use

```
agent-harness setup                    # first run: questions, then profile + apply + check (or import an existing profile)
agent-harness setup --plain            # force the line prompts (the optional TUI, pip install 'agent-harness[tui]', is used when installed and the terminal allows it)
agent-harness setup --edit voice       # re-ask one section, re-render only its marked block
agent-harness setup --answers a.json   # no questions (CI, scripts); see examples/answers.json
agent-harness setup --answers-template  # limited terminal? write a commented answers file, edit it in your editor, then setup --answers FILE
agent-harness apply --dry-run          # print the plan
agent-harness apply                    # link the hub and every enabled harness, fetch missing public skills and rules
agent-harness check                    # verify the wiring, exit 1 on FAIL
agent-harness export --lean out.zip    # pack the profile (--with-secrets encrypts tokens)
agent-harness import out.zip           # restore, apply, check, print manual steps
agent-harness import --notes out.zip     # profile came from git: restore only what the zip has and the checkout lacks (notes, local files)
agent-harness probe --checkout REPO    # send the profile's probe questions to claude and cursor-agent, save the answers
```

Every command takes `--profile` (default `~/.agent-profile`). Python 3.9+, standard library only; the optional `[tui]` extra adds questionary for the setup prompts (`openssl`
for secrets, `git` or network access for public skills). How the wizard works and what `answers.json` holds:
[docs/setup.md](docs/setup.md). In a terminal where you cannot copy, paste or press Ctrl+C safely, use the answers-template path described there. Two optional skills ship in `agent_harness/data/skills/` (`harness-check`, `harness-migrate`); setup offers them.

## Tests

```
python3 -m unittest discover tests
python3 tools/privacy_lint.py          # generic privacy shapes, plus your own terms from a private patterns file
python3 tests/real_profile.py --profile PROFILE --answers PROFILE/answers.json
python3 tests/roundtrip.py --profile PROFILE
python3 tests/parity.py --profile PROFILE --real-home "$HOME" --reference links.txt --fixture fixture.json
```

`real_profile.py` shows which settings of a hand-written profile no wizard question covers.
`roundtrip.py` exports a real profile with `--lean`, imports it into a sandbox `HOME` through the zip's
`bootstrap.sh` with a local clone of this repo (commit first: the clone is `HEAD`), and compares the sandbox hub
with the real one by link paths and content hash.

`parity.py` runs `apply` twice in a throwaway `HOME`, then diffs the link map against `links.txt`
(`path -> target` per line); see `python3 tests/parity.py --help` for the fixture format.
To preview a profile without touching your real `HOME`, run `HOME=$(mktemp -d) bin/agent-harness apply --dry-run --profile PROFILE`.

The privacy lint scans tracked and untracked files plus commit messages. Personal terms never go in this repo: put
them one per line in `~/.agent-profile/privacy-patterns.txt` (or point `AGENT_HARNESS_PRIVACY_PATTERNS` at a file) and run
`python3 tools/privacy_lint.py --install-pre-push` once to lint before every push.

MIT licensed.
