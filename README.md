# agent-harness

One hub (`~/.agents`) wired into every coding-agent harness (Claude Code, Cursor, Codex, Antigravity),
generated from a private profile. This repo holds the tooling only; rules, skills, memory and notes live
in your profile (see [docs/profile-schema.md](docs/profile-schema.md)).

```
agent-harness apply --profile ~/.agent-profile --dry-run
agent-harness apply --profile ~/.agent-profile
```

Python 3.9+, standard library only. Status: `apply` is implemented; `setup`, `check`, `export`, `import`,
`probe` are stubs.

## Tests

```
python3 -m unittest discover tests
python3 tests/parity.py --profile PROFILE --real-home "$HOME" --reference links.txt --fixture fixture.json
```

`parity.py` runs `apply` twice in a throwaway `HOME`, then diffs the link map against `links.txt`
(`path -> target` per line); see `python3 tests/parity.py --help` for the fixture format.
To preview a profile without touching your real `HOME`, run `HOME=$(mktemp -d) bin/agent-harness apply --dry-run --profile PROFILE`.

MIT licensed.
