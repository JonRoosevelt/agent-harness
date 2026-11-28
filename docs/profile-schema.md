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
| `skills` | list of `{name, source}` | See below. |
| `commands_dir` | path | `~/.claude/commands`, `~/.cursor/commands`. |
| `agents_dir` | path | `~/.claude/agents`, `~/.cursor/agents`. |
| `scripts_dir` | path | `~/.agents/scripts`. |
| `memory_dir` | path | Linked as `~/.agents/memory` (no link when it already is that folder). Each folder `<name>` inside it becomes Claude's project memory for the checkout named `<name>` under a code root: `~/.claude/projects/<key>/memory`. |
| `projects_dir` | path | Linked as `~/.agents/projects`. Each folder `<repo>` inside it is exposed as `.artifacts` in every checkout and worktree whose `origin` remote is named `<repo>`, and `/.artifacts` is added to the repo's `info/exclude`. |
| `code_roots` | list of paths | Folders whose direct children are checkouts. Symlinked children are skipped. |
| `cursor_hooks.dir`, `cursor_hooks.config` | paths | `~/.cursor/hooks`, `~/.cursor/hooks.json`. |
| `links` | list of `{src, dest}` | Escape hatch: extra links, applied last. |

### Skills

```json
{ "name": "my-skill", "source": { "kind": "local", "path": "skills/my-skill" } }
{ "name": "upstream",  "source": { "kind": "github", "repo": "owner/repo/path/in/repo", "sha": "<commit hash>" } }
```

- `local`: linked as `~/.agents/skills/<name>` and `~/.claude/skills/<name>`. When the path already is
  `~/.agents/skills/<name>` the hub link is skipped (the folder is used in place).
- `github`: pinned by commit hash. Fetching is not implemented yet; `apply` links
  `~/.claude/skills/<name>` to `~/.agents/skills/<name>` and reports `missing` while that folder is absent.

Antigravity reads `~/.gemini/config/skills`, linked to `~/.agents/skills`; the T3 mirror
(`~/.t3/userdata/providers/antigravity/*/config/rules`) is linked to `~/.gemini/config/rules`.

## Behaviour

- Idempotent: a link that already resolves to the wanted source is `ok` (relative and absolute forms are equal).
- A link pointing elsewhere is replaced (`update`). A real file or folder in the way is left alone and reported as `skip`.
- A missing source is reported as `missing`; nothing is created for it.
- Exit code 1 when anything was `skip` or `missing`, 2 on a profile error.
- `--dry-run` prints the same plan and writes nothing.
