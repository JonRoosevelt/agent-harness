# agent-harness

One hub (`~/.agents`) wired into every coding-agent harness (Claude Code, Cursor, Codex, Antigravity),
generated from a private profile. This repo holds the tooling only; rules, skills, memory and notes live
in your profile (see [docs/profile-schema.md](docs/profile-schema.md)).

```
agent-harness apply --dry-run          # print the plan
agent-harness apply                    # link the hub and every enabled harness, generate Cursor hooks
agent-harness check                    # verify the wiring, exit 1 on FAIL
agent-harness export --lean out.zip    # pack the profile (--with-secrets encrypts tokens)
agent-harness import out.zip           # restore, apply, check, print manual steps
```

Every command takes `--profile` (default `~/.agent-profile`). Python 3.9+, standard library only (`openssl`
for secrets). Status: `apply`, `check`, `export`, `import` and `refresh` are implemented; `setup` and `probe` are stubs.

## Tests

```
python3 -m unittest discover tests
python3 tests/roundtrip.py --profile PROFILE
python3 tests/parity.py --profile PROFILE --real-home "$HOME" --reference links.txt --fixture fixture.json
```

`roundtrip.py` exports a real profile with `--lean`, imports it into a sandbox `HOME` through the zip's
`bootstrap.sh` with a local clone of this repo (commit first: the clone is `HEAD`), and compares the sandbox hub
with the real one by link paths and content hash.

`parity.py` runs `apply` twice in a throwaway `HOME`, then diffs the link map against `links.txt`
(`path -> target` per line); see `python3 tests/parity.py --help` for the fixture format.
To preview a profile without touching your real `HOME`, run `HOME=$(mktemp -d) bin/agent-harness apply --dry-run --profile PROFILE`.

MIT licensed.
