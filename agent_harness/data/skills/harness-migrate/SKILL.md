---
name: harness-migrate
description: Move the agent setup (private profile, rules, skills, memory, notes) to a new machine or back it up with agent-harness export and import. Use for "new computer", "migrate my agent setup", "back up my setup", "restore my setup".
---

# harness-migrate

The whole setup lives in one private profile folder (default `~/.agent-profile`). `export` packs it, `import`
restores it and rebuilds every link. Nothing is rebuilt from memory: if it is not in the profile, it does not move.

## Export (old machine)

```
agent-harness export --lean out.zip
agent-harness export --with-secrets out.zip
```

- **Lean** (`--lean`): the profile without the media and QA folders listed in `backup.lean_exclude`. Small, safe to
  share with yourself over any channel. No secrets.
- **With secrets** (`--with-secrets`, or `backup.with_secrets: true` in `profile.json`): also packs the files in
  `backup.secrets` (tokens, MCP configs), encrypted with a passphrase (`MIGRATE_PASSPHRASE` or a prompt). Keep the zip
  and the passphrase apart. `--no-secrets` overrides the profile default for one run.
- The zip also carries `bootstrap.sh`, `MANIFEST.txt` and `meta.json`. Without `out.zip` the file lands in
  `backup.export_dir` (default `~/Desktop`).
- Links that leave the profile folder are skipped and listed. Read that list: those targets are not in the zip.

## Import (new machine)

1. Install git and Python 3.9+. Unzip only `bootstrap.sh` from the export: `unzip out.zip bootstrap.sh`.
2. `./bootstrap.sh out.zip` installs the tool and runs the import. Or, with the tool already installed:
   `agent-harness import out.zip`.
3. Import restores the profile and the extra folders, decrypts secrets, runs `apply` and `check`, and prints the manual
   steps left.
4. A different existing file is never overwritten: it is kept as `<name>.pre-migrate`.

`agent-harness setup` can also start from an export: pick "an existing profile" and give it the zip, a folder or a
private git URL.

## Manual steps that stay manual

- Sign in again in every harness (Claude Code, Cursor, Codex, Antigravity).
- Cursor account User Rules: paste the text import prints (it comes from `cursor/user-rules.txt`).
- Clone your repos under the code roots, then rerun `agent-harness apply`: it links `.artifacts` and project memory.
- Reinstall the bot app, if you run one, and redo its tokens when the export had no secrets.
- Skills with their own dependencies (`node_modules`) need their install step rerun.

Finish with `agent-harness check` (see the harness-check skill).
