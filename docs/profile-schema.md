# profile.json

The profile is the private half of the setup. `agent-harness apply` reads `profile.json` and links
`~/.agents` and every enabled harness from it. The tool ships no rules, skills or answers of its own.

Default location: `~/.agent-profile/profile.json` (`--profile` takes a folder or a file).
Unknown keys are an error, so typos surface instead of being ignored.

## Paths

Every path is one of: `~/...` (the current `HOME`), absolute, or relative to the folder that holds
`profile.json`. Sources are linked as written, never resolved to a real path.

## Fields

All fields except `version` are optional; a missing field means that wiring is skipped.

| Field | Type | What `apply` does with it |
|---|---|---|
| `version` | `1` | Required. |
| `harnesses` | list of `claude`, `cursor`, `codex`, `antigravity` | Adapters to run. Default: all four. |
| `instructions` | path to a file | `~/.agents/AGENTS.md`, `~/.codex/AGENTS.md`, `~/.gemini/config/rules/agents.md` link to it; `~/.claude/CLAUDE.md` gets the line `@~/.agents/AGENTS.md` prepended (the file itself is never replaced). |
| `rules.dir` | path to a folder | Linked as `~/.agents/rules` and `~/.cursor/rules`. |
| `rules.files` | list of paths, in order | Linked into `~/.agents/rules/` one by one when `rules.dir` is absent, and into `~/.gemini/config/rules/<stem>.md` for Antigravity. |
| `rules.public` | list of `{name, source}` | Public rule files, same `source` shape as a GitHub skill with `path` = the vendored file. `apply` fetches a missing copy (and its `LICENSE` next to it). |
| `skills` | list of `{name, source}` | See below. |
| `commands_dir` | path | `~/.claude/commands`, `~/.cursor/commands`. |
| `agents_dir` | path | `~/.claude/agents`, `~/.cursor/agents`. |
| `scripts_dir` | path | `~/.agents/scripts`. |
| `memory_dir` | path | Linked as `~/.agents/memory` (no link when it already is that folder). An empty real folder in the way is removed; a non-empty one is reported as `skip`. Each folder `<name>` inside it becomes Claude's project memory for the checkout named `<name>` under a code root: `~/.claude/projects/<key>/memory`. |
| `projects_dir` | path | Linked as `~/.agents/projects`. Each folder `<repo>` inside it is exposed as `.artifacts` in every checkout and worktree whose `origin` remote is named `<repo>`, and `/.artifacts` is added to the repo's `info/exclude`. |
| `code_roots` | list of paths | Folders whose direct children are checkouts. Symlinked children are skipped. |
| `artifacts_exclude` | list of repo names | Repos that have a folder in `projects_dir` but must not get a `.artifacts` link. |
| `cursor_hooks` | object | Generates `~/.cursor/hooks.json` and the scripts in `~/.cursor/hooks/`. See below. |
| `cursor_user_rules` | path to a text file | Text `import` prints as the manual "Cursor account User Rules" step. |
| `claude.plugins` | `{marketplaces, plugins}` | Claude Code plugins. See below. |
| `integrations.install_hints` | object: binary name to text | Shown by `check` and `import` next to a hook command that is not installed. |
| `antigravity_hooks` | path to a file | Rendered to `~/.gemini/config/hooks.json`. See below. |
| `codex_config` | path to a file | Rendered to `~/.codex/config.toml` (mode 600). See below. |
| `links` | list of `{src, dest}` | Escape hatch: extra links, applied last. |
| `backup` | object | What `export` packs besides the profile folder. See below. |
| `probe` | `{questions, key?, out_dir?}` | Used by `probe`: a questions file, the answer key (keep it outside `~/.agents`) and where to save answers (default `<profile>/probe-runs`). |
| `bot` | `{dir, brief?, policy?}` | Optional bot profile folder (defaults `brief.md`, `policy.md` inside it); `check` verifies the brief loads `~/.agents/AGENTS.md`. |
| `check` | object | Personal inputs for `check`. See below. |

### Skills

```json
{ "name": "my-skill", "source": { "kind": "local", "path": "skills/my-skill" } }
{ "name": "upstream",  "source": { "kind": "github", "repo": "owner/repo/path/in/repo", "sha": "<commit hash>", "path": "skills/upstream" } }
```

- `local`: linked as `~/.agents/skills/<name>` and `~/.claude/skills/<name>`. When the path already is
  `~/.agents/skills/<name>` the hub link is skipped (the folder is used in place).
- `github`: pinned by commit hash. `path` is the vendored copy in the profile (default `vendor/skills/<name>`);
  when it is missing `apply` fetches `repo` at `sha` into it (GitHub tarball, `git` as fallback; an optional `url`
  names another git host) and reports `fetch`, or `missing` when the fetch fails. `~/.agents/skills/<name>` links to the
  copy and `~/.claude/skills/<name>` to that.

Antigravity reads `~/.gemini/config/skills`, linked to `~/.agents/skills`; the T3 mirror
(`~/.t3/userdata/providers/antigravity/*/config/rules`) is linked to `~/.gemini/config/rules`.

### Cursor hooks

```json
"cursor_hooks": {
  "instructions": true,
  "rtk": true,
  "code_review_graph": true,
  "extra": [
    { "event": "sessionStart", "position": "first", "command": "/path/to/tool session" },
    { "event": "preToolUse", "command": "/path/to/tool pre", "matcher": "Write", "timeout": 10 }
  ]
}
```

- Presence of the key turns generation on: `~/.cursor/hooks.json` becomes a regular file (a link in the way is
  replaced, a different real file is kept once as `hooks.json.pre-agent-harness`) and the scripts of the enabled
  integrations are written to `~/.cursor/hooks/`.
- `instructions`: at session start injects `~/.agents/AGENTS.md` as context and refreshes the `.artifacts` links
  for the workspace (`agent-harness refresh`). `rtk` rewrites shell commands through `rtk`. `code_review_graph`
  updates and reports the code-review-graph. The last two scripts do nothing when their binary is missing.
- `extra`: raw entries for machine tools of your own. `event` and `position` are consumed; every other key
  (`command`, `matcher`, `timeout`) is copied into the entry. Per event the order is: `position: "first"`
  extras, the built-ins, then `position: "last"` extras (the default), each group in file order.

- `check` and `import` warn for every executable the generated hooks call that is not found (the built-ins need
  `jq` and their own binary; for `extra`, the first word of `command`, plus the script path when it is run through
  `sh`, `bash`, `zsh`, `python` or `node`). `integrations.install_hints` maps a binary name to the text shown next to
  the warning; without one the message is generic.

### Claude Code plugins

```json
"claude": { "plugins": {
  "marketplaces": [{ "name": "tools", "source": "owner/repo" }],
  "plugins": [{ "name": "my-plugin@tools", "enabled": true }]
} }
```

- `source` is whatever `claude plugin marketplace add` takes: `owner/repo`, a git URL or a path.
- `apply` asks the `claude` CLI what is installed and prints the missing lines, marketplaces first:
  `claude plugin marketplace add <source>`, `claude plugin install <name@marketplace>`, and
  `claude plugin enable <name@marketplace>` for a plugin that is installed but disabled. With no `claude` CLI every
  enabled plugin counts as missing. `apply --install-plugins` runs those lines (never with `--dry-run`).
- Entries with `enabled: false` are only a record; they are never installed or checked.
- A marketplace Claude Code ships with (such as `claude-plugins-official`) can be listed too; one that is used but not
  listed is reported so you can add its source.
- `check` warns once per enabled plugin that is not installed and enabled; `import` prints the lines as a manual step.

### Rendered machine files

`antigravity_hooks` and `codex_config` point at files inside the profile. `apply` writes them to
`~/.gemini/config/hooks.json` and `~/.codex/config.toml`, replacing `$HOME` with the real home directory (a different
real file already there is kept once as `<name>.pre-agent-harness`). Both files are rewritten by their tools too,
so `check` only warns when the copy differs. Use this only for files without secrets; a file that holds a key
belongs in `backup.secrets` and stays where it is.

### Backup

```json
"backup": {
  "extra": [{ "path": "~/some/bot-profile", "exclude": ["logs", ".env", "*.lock"] }],
  "lean_exclude": ["*.mp4", "artifacts/"],
  "secrets": ["~/some/bot-profile/.env"]
}
```

- `export` packs the whole profile folder (links that stay inside it are kept, others are listed and skipped)
  plus each `extra` path under HOME, minus its `exclude` names (a trailing `/` matches folders only).
- `--lean` also drops names matching `lean_exclude` inside `projects_dir`.
- `export_dir` is the default folder for `export` (default `~/Desktop`); `with_secrets: true` makes `--with-secrets` the
  default (`--no-secrets` overrides it for one run).
- `--with-secrets` packs the `secrets` files (under HOME) encrypted with `openssl enc -aes-256-cbc -pbkdf2`;
  the passphrase comes from `MIGRATE_PASSPHRASE` or a prompt.

### Check

All keys optional.

| Key | Meaning |
|---|---|
| `personal_paths` | Checkout-relative folders where untracked or ignored files mean personal rules, skills or commands leaked into a checkout. |
| `personal_files` | Checkout-relative files that must not exist. |
| `required_skills` | Skills that must exist in `~/.agents/skills`. |
| `stale_patterns` | Regexes that must not appear in skills, memory, instructions, project notes or the bot policy. |
| `probe_marker` | Text whose presence anywhere under `~/.agents` (links followed) means a probe answer key is reachable. |
| `allow_duplicate_skills` | Skill names allowed to exist both in the hub and in a checkout. |

## Commands

- `setup`, `probe`: see [setup.md](setup.md); `probe --checkout REPO` runs `probe.questions` through `claude -p` and `cursor-agent -p` from that checkout and saves each answer. Scoring stays manual.
- `apply [--dry-run]`: described under Behaviour.
- `check`: prints `PASS`, `FAIL`, `WARN` or `SKIP` per check and exits 1 on any `FAIL`. `SKIP` means a prerequisite
  is absent (no checkout of a repo that has notes, no T3 Antigravity config, no bot brief). `WARN` marks duplicate
  skill names across the hub and checkouts, and linked skills that are neither in git nor in the profile.
- `refresh [checkout ...]`: links `.artifacts` into the given checkouts (all of them without arguments). Meant for
  a session-start hook; silent and exit 0 unless the profile is invalid.
- `export [--lean] [--with-secrets] [out.zip]`: one zip with `profile/`, `home/` (the `backup.extra` paths),
  `secrets.enc`, `MANIFEST.txt`, `meta.json` and `bootstrap.sh`, which installs this tool (git clone, or pip from
  git) and runs `import`. The source repo comes from this tool's `origin` remote, or `AGENT_HARNESS_REPO`.
- `import <zip> [--profile DIR]`: restores into HOME (a differing existing file is kept as `<name>.pre-migrate`),
  decrypts secrets, runs `apply` and `check`, then prints manual steps (harness logins, the Cursor User Rules text,
  cloning repos, the bot app).

## Behaviour

- Idempotent: a link that already resolves to the wanted source is `ok` (relative and absolute forms are equal).
- A link pointing elsewhere is replaced (`update`). A real file or folder in the way is left alone and reported as `skip`.
- A missing source is reported as `missing`; nothing is created for it.
- Exit code 1 when anything was `skip` or `missing`, 2 on a profile error.
- `--dry-run` prints the same plan and writes nothing.
