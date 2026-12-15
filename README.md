# ai-skills

Personal Claude Code plugins and skills, distributed as a plugin marketplace.

## Table of Contents

- [Plugins](#plugins)
- [Usage](#usage)
- [Installation](#installation)
  - [Updating an installed plugin](#updating-an-installed-plugin)
  - [Claude Code on the web](#claude-code-on-the-web)
- [Evals](#evals)
  - [How it works](#how-it-works)
  - [Where the results are](#where-the-results-are)
  - [How to run](#how-to-run)
- [Contributing](#contributing)

## Plugins

- **life-skills** — Personal life-organization skills: `conduct-interview`, `create-task`, `organize-documents`, `organize-meeting-notes`, `triage`, `writing`.
- **software-development** — Software development workflow skills: `analyze-logs`, `commit`, `create-branch`, `create-github-issue`, `fix-pr-checks`, `implement-feature`, `land-pr`, `pr`, `resolve-pr-comments`, `resolve-sonarqube-issues`, `review-code`, `review-readme`, `sync-memory`, `tidy-workspace`, `update-dependabot-bulk`.
- **utilities** — General-purpose utility skills: `build-soccer-scoresheet`, `transcribe-apple-notes-to-dayone` (macOS only).

## Usage

Once a plugin is installed, its skills activate in two ways:

- **Automatically**: describe what you want in conversation, and a skill whose
  description matches the request loads on its own (e.g. "commit these
  changes" triggers `commit`; "triage my inbox" triggers `triage`).
- **Explicitly**: invoke a skill by name as a slash command in the form
  `/<plugin>:<skill>`, optionally with arguments:

```text
/software-development:commit
/software-development:land-pr https://github.com/owner/repo/pull/42
/life-skills:triage
```

## Installation

Add this repo as a plugin marketplace in Claude Code:

```text
/plugin marketplace add dcwalker/ai-skills
```

Then install a plugin from it:

```text
/plugin install life-skills@dcwalker-skills
/plugin install software-development@dcwalker-skills
/plugin install utilities@dcwalker-skills
```

Run `/plugin` to browse installed and available plugins, or to update/remove one later.

### Updating an installed plugin

An installed plugin stays pinned to the commit it was installed at, so refreshing
the marketplace alone does not pick up new skills. Update the marketplace, then
each plugin, and restart:

```bash
claude plugin marketplace update dcwalker-skills
claude plugin update life-skills@dcwalker-skills
claude plugin update software-development@dcwalker-skills
claude plugin update utilities@dcwalker-skills
```

Why the two stages are needed, and how to confirm an update landed with
`claude plugin list`, is in [Updating an installed plugin](docs/updating-plugins.md).

### Claude Code on the web

Cloud sessions do not carry over plugins installed locally, and `/plugin` is
unavailable there. Install the plugins from the cloud environment's **Setup
script** instead. The script, why each line ends in `|| true`, and how to recover
a cached failed install are in
[Claude Code on the web](docs/claude-code-on-the-web.md).

## Evals

Every skill in this repo ships its own outcome-focused eval suite, following
[Anthropic's guide to evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents):
grade the final state a skill produced rather than the steps it took, include
both positive cases (clean scenario, the skill should act) and negative cases
(ambiguous scenario, the skill should ask or decline), and verify results
against ground truth instead of trusting the executor's self-report.

### How it works

- Each skill defines its cases in `plugins/<plugin>/skills/<skill>/evals/evals.json`
  (prompt, expected outcome, and gradeable expectations) with per-case fixtures
  under `evals/fixtures/<id>/`.
- Every trial runs in an isolated scratch environment. External systems are
  mocked at their natural seam: a fixture-driven fake `gh` CLI on `PATH` for
  GitHub-touching skills, an opt-in fixture hook for SonarQube, stub
  `sonar-scanner`, trash, Apple Notes, Day One, and OCR commands for the
  skills that shell out to them, and real protocol-compliant MCP stub servers
  (Trello, Gmail, Jira, Slack, Calendar, Claude Docs, Contacts) for
  MCP-dependent skills, swapped in via `claude --strict-mcp-config`.
- An executor runs the skill against the trial's prompt; grading then checks
  the actual final state: files and git history, stub call logs, and final
  stub-state snapshots diffed against the seed.
- A small set of golden-path cases can run against a real disposable GitHub
  sandbox repo (gated by `EVAL_GH_SANDBOX_REPO`/`EVAL_GH_SANDBOX_TOKEN`; they
  skip cleanly when unset) to catch stub/reality drift.
- The `review-code` skill's skill-quality mode uses these suites for
  regression review: when a PR touches a skill, it runs static checks and, on
  explicit request, re-runs the skill's evals and diffs the results against
  the committed baseline.

### Where the results are

Each skill's committed baseline is the result of record: a human-readable
`benchmark-baseline.md` report (summary stats, per-eval pass rates, and notes
on every finding), with `benchmark-baseline.json` alongside it holding the
underlying data.

**life-skills:**
[conduct-interview](plugins/life-skills/skills/conduct-interview/evals/benchmark-baseline.md) ·
[create-task](plugins/life-skills/skills/create-task/evals/benchmark-baseline.md) ·
[organize-documents](plugins/life-skills/skills/organize-documents/evals/benchmark-baseline.md) ·
[organize-meeting-notes](plugins/life-skills/skills/organize-meeting-notes/evals/benchmark-baseline.md) ·
[triage](plugins/life-skills/skills/triage/evals/benchmark-baseline.md) ·
[writing](plugins/life-skills/skills/writing/evals/benchmark-baseline.md)

**software-development:**
[analyze-logs](plugins/software-development/skills/analyze-logs/evals/benchmark-baseline.md) ·
[commit](plugins/software-development/skills/commit/evals/benchmark-baseline.md) ·
[create-branch](plugins/software-development/skills/create-branch/evals/benchmark-baseline.md) ·
[create-github-issue](plugins/software-development/skills/create-github-issue/evals/benchmark-baseline.md) ·
[fix-pr-checks](plugins/software-development/skills/fix-pr-checks/evals/benchmark-baseline.md) ·
[implement-feature](plugins/software-development/skills/implement-feature/evals/benchmark-baseline.md) ·
[land-pr](plugins/software-development/skills/land-pr/evals/benchmark-baseline.md) ·
[pr](plugins/software-development/skills/pr/evals/benchmark-baseline.md) ·
[resolve-pr-comments](plugins/software-development/skills/resolve-pr-comments/evals/benchmark-baseline.md) ·
[resolve-sonarqube-issues](plugins/software-development/skills/resolve-sonarqube-issues/evals/benchmark-baseline.md) ·
[review-code](plugins/software-development/skills/review-code/evals/benchmark-baseline.md) ·
[review-readme](plugins/software-development/skills/review-readme/evals/benchmark-baseline.md) ·
[sync-memory](plugins/software-development/skills/sync-memory/evals/benchmark-baseline.md) ·
[tidy-workspace](plugins/software-development/skills/tidy-workspace/evals/benchmark-baseline.md) ·
[update-dependabot-bulk](plugins/software-development/skills/update-dependabot-bulk/evals/benchmark-baseline.md)

**utilities:**
[build-soccer-scoresheet](plugins/utilities/skills/build-soccer-scoresheet/evals/benchmark-baseline.md) ·
[transcribe-apple-notes-to-dayone](plugins/utilities/skills/transcribe-apple-notes-to-dayone/evals/benchmark-baseline.md)

Repo-wide: `python3 evals/lib/report.py` prints one table across every
committed baseline: per-skill eval counts, expectation pass rates, baseline
dates, and totals.

### How to run

- Most skills: `evals/lib/run-eval.sh <skill-evals-dir> <eval-id> <run-dir>`
  prepares an isolated trial (scratch repo, stubs on `PATH`, fixture env
  vars); the executor is then a Claude subagent pointed at the prepared
  workspace.
- MCP-backed skills (`organize-meeting-notes`, `triage`, `writing`): trials must be real `claude -p`
  subprocesses. Run `bash evals/lib/run-mcp-trials.sh <skill-evals-dir>`
  (`triage`'s `plugins/life-skills/skills/triage/evals/run-trials.sh` is a
  thin caller of it); it wires the MCP stubs via `evals/lib/run-mcp-eval.sh`
  and saves per-trial transcripts, call logs, final state, and metrics for
  grading. The driver passes an explicit
  `--allowedTools` allowlist rather than `--dangerously-skip-permissions`, so
  it runs as root, in a container, in CI, or delegated to an in-session Bash
  call — the nested `claude` inherits the parent session's credentials.
- Multi-turn MCP evals: set `SIMULATED_USER=1` on the driver so a model plays
  the user in every eval without a `follow_ups` key; without it those trials
  stop after the first turn. `SIMULATED_USER_MAX_TURNS` caps its replies
  (default 40).
- Trial output defaults to `<skill-evals-dir>/.trial-runs/`, which is
  gitignored but leaves `evals.json` and `fixtures/` a few directories above
  each trial's own working directory. The driver honors `TRIALS_DIR`, which
  puts the workspaces outside the repo:

  ```bash
  TRIALS_DIR=/tmp/writing-trials bash evals/lib/run-mcp-trials.sh \
    plugins/life-skills/skills/writing/evals
  ```
- One-time setup for the MCP stubs (isolated venv):

  ```bash
  uv venv --python 3.11 evals/lib/mcp-stub/.venv
  uv pip install --python evals/lib/mcp-stub/.venv/bin/python3 -r evals/lib/mcp-stub/requirements.txt
  ```

Full details on the eval workflow, including the fixture and cassette formats
and how to add a new eval, are in [evals/README.md](evals/README.md).

## Contributing

Coding standards, testing expectations (including the eval requirements for
new and modified skills), and documentation guidelines are in
[CONTRIBUTING.md](CONTRIBUTING.md). Directives specific to AI coding agents
working in this repo are in [AGENTS.md](AGENTS.md).

Every pull request runs two GitHub Actions workflows from
[`.github/workflows/`](.github/workflows/):

- **Claude PR Review** reviews non-draft PRs on open, using this repo's
  `review-code` skill as the rubric. Comment `/re-review` to run it again;
  the `skip-code-review` label skips it.
- **Sensitive info check** scans for denylisted personal information on PRs,
  pushes to `main`, and a weekly schedule.

The repo's [`.mcp.json`](.mcp.json) connects agents working here to
SonarCloud's MCP server, reading the token from the `SONAR_TOKEN` environment
variable.
