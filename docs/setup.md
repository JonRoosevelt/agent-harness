# setup

`agent-harness setup` asks, in order: start from a new profile or an existing one (migration zip, folder, private
git URL), then harnesses, language, voice, engineering style, rules, skills, projects, integrations, bot (optional)
and backup. Enter accepts the recommended answer. It writes the profile folder (default `~/.agent-profile`), runs
`apply` and `check`, and prints the manual steps left. A non-empty profile folder is refused without `--force`
(which keeps what is there and never overwrites a hand-written `AGENTS.md`).

```
setup [--profile DIR] [--answers FILE] [--answers-template [FILE]] [--edit SECTION] [--import SOURCE] [--force] [--no-apply]
```

- `--answers FILE`: no questions; the file overrides the recommended defaults. Unknown keys are an error. `//` comments are allowed in the file.
- `--answers-template [FILE]`: write a commented answers file (default `agent-harness-answers.jsonc`), prefilled with the recommended
  defaults and what was detected here (harnesses, code folders, binaries on `PATH`, enabled Claude plugins). Nothing else is touched and
  nothing is asked. An existing file is kept unless `--force`.
- `--edit SECTION`: re-ask one section (or take it from `--answers`), update `answers.json` and `profile.json`,
  re-render only that section's marked block of `AGENTS.md`.
- `--import SOURCE`: skip the questions and bring an existing profile in; same as choosing it in the first question.
  A profile kept in a private git repo plus a lean zip of the unversioned notes: `setup --import <git URL>`, then `import --notes <zip>` (restores only files the checkout lacks, never replaces one).
- `--no-apply`: write the profile, skip `apply` and `check`.

## Limited terminals (no copy, paste or safe Ctrl+C)

The recommended path when the terminal is awkward, for example an embedded one:

```
agent-harness setup --answers-template ~/setup-answers.jsonc   # writes the file, asks nothing
# edit it in your editor: every field has a comment above it
agent-harness setup --answers ~/setup-answers.jsonc
```

The file is JSON with `//` line comments (a `//` inside a string, such as a URL, is not a comment). Delete the fields you
want left at the recommended default; leave `rules.entries` as `null` to derive the rules from the voice and engineering answers.

## Interactive session

- Each section is labelled `[3/11] voice`. Type `back` (or `<`) at any prompt: on the first prompt of a section it redoes
  the previous section, later in a section it restarts that section; your earlier answers show as the defaults.
- Before anything is written the answers are printed as a summary, then `Write the profile? [Y/n/edit <section>]`.
  `edit voice` re-asks just that section; `n` quits with nothing written.
- Ctrl+C (or Ctrl+D) never kills the wizard: it asks `Quit setup? [y/N]`, and `N` returns to the same question.
- Answers are saved after every question in `<profile>.setup-draft.json` (next to the profile folder, mode 600). The next
  `setup` offers to resume, start over or delete the draft; a successful setup deletes it.
- Arrow keys, history and backspace work where Python has `readline` (macOS and Linux); Tab completes paths at the prompts
  that take one. Without `readline` the prompts still work, just without line editing.
- Every prompt and answer is logged to `~/.agent-harness/setup-<timestamp>.log` (mode 600); its path is printed at the start
  and at the end. The wizard asks for no secrets, so the log holds none; a prompt that ever takes one must stay out of it.

## Optional TUI

`pip install 'agent-harness[tui]'` adds [questionary](https://github.com/tmbo/questionary) (prompt_toolkit). In a real terminal
setup then shows arrow-key selects with the recommended item preselected, checkbox lists (Space ticks) for harnesses, plugins and
other multi-picks, yes/no as Yes/No selects, text fields prefilled with the default, and Tab completion for paths (the last
entry of a comma-separated list completes). `← back` is the last choice of every select and checkbox list; typing `back` in a
text field does the same. The summary becomes a menu: Write the profile, Edit a section, Quit without writing. Ctrl+C still asks
before quitting, the draft is still saved, and the session log still records every question and answer.

The line prompts above stay the default and the fallback: `--plain` forces them, and so do piped stdin, `--answers`,
`NO_COLOR`, `TERM=dumb` and a missing questionary.

## What it writes

| File | What |
|---|---|
| `profile.json` | the tool's input; hand-written keys are kept when a section is edited |
| `answers.json` | the answers (with skills and rules already resolved), read by `--edit` |
| `AGENTS.md` | the hub instructions, assembled from the answers |
| `rules/`, `skills/`, `vendor/` | rule files, moved or bundled skills, vendored public skills |
| `cursor/user-rules.txt` | text for Cursor's account User Rules (pointer plus the language and voice line) |

Generated parts of `AGENTS.md` sit between `<!-- agent-harness:begin NAME -->` and `<!-- agent-harness:end NAME -->`
(`language`, `voice`, `harnesses`, `rules`, `engineering`, `projects`, `bot`). Text outside the markers is yours and is
never rewritten. A hand-written `AGENTS.md` without markers (or one given as `instructions_file`) is left untouched.
`cursor/user-rules.txt` is regenerated only while it still equals the last generated text.

## answers.json

All keys optional; this is the shape with its recommended defaults.

```json
{
  "harnesses": ["claude", "cursor", "cursor-t3", "codex", "antigravity", "t3"],
  "language": { "reply": "mirror | fixed", "reply_language": "", "artifacts": "English" },
  "voice": { "style": "plain | caveman-lite | caveman-full | caveman-ultra | custom", "custom": "",
             "headings": "avoid | allow", "tables": "avoid | allow", "closing_questions": false,
             "report": true, "report_headings": ["Summary", "Changes", "Open questions"] },
  "engineering": { "simplest": false, "comments": "why-only | normal",
                   "commit_policy": "ask | workflows | autonomous", "commit_workflows": [] },
  "rules": { "entries": null },
  "skills": { "entries": [], "bundled": ["harness-check", "harness-migrate"] },
  "plugins": { "marketplaces": [], "entries": [] },
  "projects": { "code_roots": [], "artifacts_exclude": [], "memory_dir": "memory", "projects_dir": "projects" },
  "integrations": { "instructions_hook": true, "rtk": false, "code_review_graph": false },
  "bot": { "enabled": false, "dir": "", "name": "the bot", "exceptions": ["chat_prose", "draft_prs", "..."] },
  "backup": { "export_dir": "~/Desktop", "with_secrets": false, "secrets": [] },
  "instructions_file": "",
  "profile_extra": {}
}
```

- `plugins`: Claude Code plugins, `marketplaces` = `{name, source}` and `entries` = `{name: "plugin@marketplace", enabled}` (see `claude.plugins` in the schema). The wizard offers the enabled plugins it finds in
  `~/.claude/settings.json`, reading only `enabledPlugins` and `extraKnownMarketplaces`.
- `harnesses`: detected ones by default. `cursor-t3` and `t3` only change the generated text and notes; the adapters
  wired are `claude`, `cursor`, `codex`, `antigravity`.
- `rules.entries`: `null` derives `caveman` from a caveman voice and `ponytail` from `engineering.simplest`.
- `integrations.rtk` and `.code_review_graph` default to whether the binary is on `PATH`; the wizard offers them only then.
- `instructions_file`: a hand-written `AGENTS.md` to copy in instead of generating one.
- `profile_extra`: keys merged last into `profile.json` (dicts merge, lists replace) for what no question covers:
  `cursor_hooks.extra`, `links`, `commands_dir`, `agents_dir`, `scripts_dir`, `backup.*`, `check`, `probe`.

## Skills

Each entry of `skills.entries` is one of:

| Entry | Meaning |
|---|---|
| `"owner/repo"` + `"pick": [...]` (object form `{"spec": ..., "pick": [...]}`) | list the repo's `SKILL.md` folders, take the picked ones |
| `"owner/repo/path"`, a GitHub URL, another git URL | one skill (or every skill under that path) |
| `"name"` | short-name search through `npx skills find` (needs `npx`); takes the exact-name match |
| a local path | a skill folder, or a folder holding several |
| `{"name": ..., "source": {...}}` | already resolved; recorded as is (what `answers.json` stores after a run) |

Public skills are fetched at a resolved commit (GitHub tarball, or `git` for private repos and other hosts), vendored
into `vendor/skills/<name>`, and recorded in `profile.json` with `repo`, `sha` and `path`. `apply` fetches any public
skill or rule whose vendored copy is missing, at the pinned commit.

A local path is classified first:

- in a git repo: linked, never copied (its repo is the backup); a team skill under `.claude/skills`, `.agents/skills`
  or `.cursor/skills` of a checkout is left out by default because it already loads inside that repo
- installed by the skills CLI (`~/.agents/.skill-lock.json`) or a Claude plugin: its public source is recorded, nothing
  is copied
- a plain folder: moved to `skills/<name>` in the profile, with a symlink left at the old path (the wizard says so
  and asks first; an explicit path in `answers.json` counts as consent)

Two entries with the same name: the wizard asks which wins and explains that with both active the agent may load
either; from `answers.json` the first one listed wins and a note says so.

## Rules

Each entry of `rules.entries` is a public name (`caveman`, `ponytail`, pinned to a commit in the tool), `owner/repo/path/to/file.mdc`,
or a local file (copied). Public rules are vendored into `rules/` with their `LICENSE` next to them as `<name>.LICENSE`,
and recorded under `rules.public` in `profile.json`.
