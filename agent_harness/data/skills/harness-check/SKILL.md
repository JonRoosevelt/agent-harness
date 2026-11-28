---
name: harness-check
description: Verify that every coding-agent harness is wired to the shared hub (~/.agents) from the private profile. Use when asked to "check the harness", "is my agent setup healthy", after editing the profile, after installing a new harness or skill, or when a harness ignores your rules.
---

# harness-check

`agent-harness check` verifies the wiring that `agent-harness apply` creates. It reads the profile (default
`~/.agent-profile/profile.json`, override with `--profile`) and changes nothing.

## When to run it

- After `agent-harness setup`, `setup --edit <section>` or any manual edit of `profile.json`.
- After installing or removing a harness, a skill, a plugin or a code checkout.
- When a harness seems to ignore your instructions: run it before debugging anything by hand.

## Run it

```
agent-harness check
```

Exit code 1 means at least one `FAIL`. `WARN` and `SKIP` never fail the run.

## Reading the output

- `PASS`: the check holds.
- `FAIL`: the wiring is broken or a rule is violated. Fix it.
- `WARN`: legal but risky. The usual ones: a skill name that exists both in the hub and in a repo (the agent may
  load either), or a linked skill that is neither in git nor in the profile (so it is not backed up).
- `SKIP`: a prerequisite is absent (no checkout of a repo that has notes, no T3 Antigravity config, no bot brief).

## Typical fixes

| Symptom | Fix |
|---|---|
| A link is missing or points elsewhere | `agent-harness apply`, then `agent-harness check` again |
| `hooks.json` differs from the profile | `agent-harness apply` regenerates it (a hand-edited file is kept once as `hooks.json.pre-agent-harness`) |
| A real file sits where a link belongs (`skip` in apply) | Move the file's content into the profile, delete the file, rerun `apply` |
| `.artifacts` link missing in a checkout or worktree | `agent-harness refresh <checkout>` or `apply` |
| Personal rules or skills found inside a checkout | Move them into the profile; the checkout must not carry them |
| Duplicate skill name (WARN) | Decide which copy wins; drop the other from the profile or the repo, or list the name under `check.allow_duplicate_skills` |
| Skill not backed up (WARN) | Move it into the profile `skills/` folder and leave a symlink, or put its folder under git |
| A public skill or rule is `missing` after apply | The pinned download failed; check the network and rerun `apply`, it fetches again |

Never edit files under `~/.agents`, `~/.claude`, `~/.cursor`, `~/.codex` or `~/.gemini` to fix a FAIL: they only
hold links and generated files. Change the profile and rerun `apply`.
