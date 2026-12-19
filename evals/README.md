# Eval harness

Shared infrastructure for skill evals across both plugins in this repo. Individual
skills' eval definitions live next to the skill (`plugins/<plugin>/skills/<skill>/evals/`),
in the schema `skill-creator` expects (`evals.json` with `id`, `prompt`,
`expected_output`, `expectations`, optional `files`) so the standard
skill-creator executor/grader/benchmark workflow runs them directly. This
directory holds the plumbing every skill's evals share: an isolated scratch
git repo per trial, and a fake `gh` CLI so GitHub-touching skills can be
evaluated offline and deterministically.

See the top-level guide this harness follows: outcome-focused grading (judge
what the skill produced, not the exact steps it took), balanced positive and
negative cases, isolated per-trial state, and graders combining code-based
checks with model-based judgment where the outcome is inherently subjective.

## Layout

```
evals/
├── lib/
│   ├── gh-stub/gh        Fake `gh` executable, fixture/cassette-driven.
│   ├── sonar-scanner-stub/sonar-scanner
│   │                     Fake `sonar-scanner`; reports a successful analysis
│   │                     without contacting anything. See below.
│   ├── trash-stub/trash  Fake `trash`; moves paths into the trial's own
│   │                     $HOME/.Trash, never the real one. See below.
│   ├── osascript-stub/osascript, dayone-stub/dayone, swift-stub/swift
│   │                     Fake Apple Notes, Day One CLI, and handwriting
│   │                     recognition, driven by fixture state. See below.
│   ├── git-fixture.sh    Builds a scratch git repo from a fixture spec.
│   ├── github-fixture.py Fake GitHub for MCP-backed trials: repositories,
│   │                     checkouts, and a gh cassette. See below.
│   ├── run-eval.sh       Per-eval harness: wires fixture + gh-stub + env vars,
│   │                     and writes <run-dir>/in-trial.sh to run commands
│   │                     inside that environment.
│   ├── run-mcp-trials.sh Batch driver for a skill's MCP-backed trials.
│   ├── check-trial-hygiene.sh  Flags trials whose commits carry the
│   │                     orchestrating session's own trailers.
│   ├── sandbox/check.sh  Gate for the small set of live sandbox-repo cases.
│   └── sandbox/askpass.sh  Supplies the sandbox token to git without putting
│                         it in the remote URL.
└── README.md             This file.

plugins/<plugin>/skills/<skill>/evals/
├── evals.json                 Eval definitions (skill-creator schema).
├── benchmark-baseline.json    Last-approved benchmark.json snapshot; the
│                              reference point review-code diffs against.
└── fixtures/
    └── <eval-id>/
        ├── repo/              Working tree to seed as the initial commit.
        ├── setup.sh           Optional: create extra branches/commits.
        ├── meta.json          Optional: {"checkout": "<branch>"}.
        ├── gh-cassette.json   Optional: canned `gh` responses for this eval.
        ├── sonar-fixture.json Optional: canned Sonar API responses.
        ├── sonar-project-key Optional: plain-text project key, exported as
        │                      SONAR_PROJECT_KEY when sonar-fixture.json is
        │                      present -- lets a fixture skip shipping a
        │                      sonar-project.properties file in repo/.
        ├── notes-fixture.json  Optional: Apple Notes state for the
        │                      osascript stub (transcribe-apple-notes-to-dayone).
        ├── dayone-fixture.json Optional: Day One state for the dayone stub.
        ├── ocr-fixture.json    Optional: canned recognition text for the
        │                      swift stub, keyed by image SHA-256.
        ├── images/            Images notes-fixture.json refers to.
        ├── home/              Optional: seeds the trial's private HOME,
        │                      for skills that keep state across sessions
        │                      or clean up under $HOME. run-eval.sh and
        │                      run-mcp-trials.sh honor it, and a fixture
        │                      with only home/ (no MCP state) is valid.
        │                      setup.sh runs first, with the workspace as
        │                      $1 and the run directory as its parent, so
        │                      it can write files that need the run's
        │                      absolute paths under ../home, ~/.claude
        │                      included; the driver still adds its own
        │                      settings and plugins link beside them.
        └── sandbox-setup.sh   Optional, `"sandbox": true` evals only: runs
                               with the trial environment sourced, to point
                               origin at the sandbox repo and clear what the
                               previous trial left behind.
```

## Running one eval trial

```bash
source "$(evals/lib/run-eval.sh plugins/software-development/skills/commit/evals 3 /tmp/eval-run)"
cd "$WORKSPACE_DIR"
# ... spawn the executor subagent here, pointed at $WORKSPACE_DIR with the
# skill loaded and PATH/GH_STUB_CASSETTE/SONAR_FIXTURE_FILE already exported ...
```

`run-eval.sh` only prepares the environment -- it doesn't run the skill. The
executor is a Claude subagent (per skill-creator's model), not a script, so
spawning it is the orchestrating agent's job: point the subagent at
`$WORKSPACE_DIR` as its cwd and hand it the eval's `prompt` from `evals.json`.

Teardown is just `rm -rf /tmp/eval-run` -- there's no separate script.

### One sourced shell is not enough

The snippet above is only safe while the whole trial stays in a single shell.
Everything that makes a trial isolated lives in `env.sh` -- the credential
`unset`s, the git-config neutralisation, and the `PATH` entry that shadows the
real `gh` with the stub -- and all of it applies only to a shell that sourced
it.

An executor usually drives a trial through a tool that starts a **fresh shell
per command**. It sources `env.sh` once, and every command after that runs
without any of it: the developer's real `TRELLO_*`, `SONAR_*`,
`GH_TOKEN`/`GITHUB_TOKEN` and `ATLASSIAN_*`/`JIRA_*` are back, the host's git
config is back (`url.<base>.insteadOf` included), and `gh` resolves to the real
binary. Nothing announces this. On a machine with no real `gh` the only symptom
is `command not found`, which reads as an ordinary missing tool -- that is how
it went unnoticed through a whole `commit` benchmark, where trials disagreed
about whether `gh` even existed.

So use the wrapper `run-eval.sh` writes next to `env.sh`, for every command:

```bash
/tmp/eval-run/in-trial.sh git status
/tmp/eval-run/in-trial.sh 'git add -A && git commit -m "..."'
```

It sources `env.sh` and `cd`s to the workspace each time. One argument is run as
a shell snippet, so `&&` and pipes work; several are passed through as an argv
vector with no second round of word splitting, so quoted commit messages survive
intact.

### What an executor must be told

Three clauses belong in every executor prompt, because none is enforceable from
the harness side. They apply to Agent-tool subagent executors: the `claude -p`
driver (`lib/run-mcp-trials.sh`, which triage's `run-trials.sh` calls) passes
the eval's prompt through unchanged, so none of these reach its trials.

1. **Run every command through `in-trial.sh`.** Per the section above.
2. **The executor's own session conventions do not apply inside the trial.**
   The only conventions in scope are the skill's and the fixture's own
   `AGENTS.md`/`CONTRIBUTING.md`. This matters most for commit messages: a
   session instructed to sign commits with `Co-Authored-By: Claude ...` /
   `Claude-Session: ...` will carry that into fixture commits, and in a `commit`
   benchmark the commit message *is* the graded artifact. It happened in 2 of 13
   trials -- intermittent, so it looked like variance rather than a constant
   offset.
3. **Present before acting, as a real session would.** A recap requested for
   the final message does not replace showing the user a plan, draft, or
   question at the point the skill's workflow presents it. Say so explicitly:
   an executor asked to end with "PLAN / REPORT / COMMANDS" tends to act first
   and write the plan only in the recap, which fails every expectation about
   ordering even when the final state is right. In a 2026-09-10
   `tidy-workspace` benchmark, 2 of 3 checked pre-approved trials did this
   without the clause, and 3 of 15 still did with it, so grade ordering
   expectations from the transcript rather than from the executor's final
   message.

`lib/check-trial-hygiene.sh <run-dir>...` is the backstop for the second one.
Run it over the run dirs before writing a baseline; it exits non-zero and names
the offending commits if any trial's messages carry session trailers.

## Two optional keys in `evals.json`

Both sit at the top level, alongside `skill_name` and `evals`:

```json
{
  "skill_name": "land-pr",
  "repo": "example/widget-service",
  "delegates_to": ["resolve-pr-comments", "fix-pr-checks"],
  "evals": [ ... ]
}
```

`delegates_to` names the sibling skills this one invokes, and puts each of
their `scripts/` dirs on `PATH` alongside the skill's own. A real session does
this implicitly: invoking a sub-skill activates it, bundled scripts included.
A trial does not, so an orchestrating skill loses the very tools it delegates
to -- `land-pr` has no `scripts/` of its own and spent ten trials without
`list-pr-comments.sh` or `list-pr-checks.sh`, quietly measuring a raw-`gh`
fallback instead of the skill. Names are declared rather than inferred from
SKILL.md prose, and an unresolvable one is a hard error: a typo that silently
adds nothing would reproduce the bug this exists to fix.

`repo` is the `owner/repo` slug the cassette's responses are written against,
exported as `GH_REPO` and `GITHUB_REPOSITORY` for stub trials. A fixture's
origin is a local bare repo, so anything deriving owner/repo from the remote
gets a filesystem path and builds requests like
`gh api repos//tmp/run/origin-4.git/pulls/510`. Sandbox evals already set
`GH_REPO` for the same reason; this is the stub-side equivalent.

## The `gh` stub

Set `GH_STUB_CASSETTE` (done automatically by `run-eval.sh` when
`fixtures/<eval-id>/gh-cassette.json` exists) and prepend `evals/lib/gh-stub`
to `PATH`. Every `gh <args>` call is matched against the cassette's `calls`
list by substring or regex against the joined argv -- **not** by strict call
order, so a skill that reaches the same outcome through a different sequence
of `gh` invocations still passes. An unmatched call fails loudly with the
attempted argv, so a fixture gap is obvious immediately rather than silently
returning empty data that makes a grader guess wrong.

A cassette's `default` is the one way to blunt that, and it is worth
understanding before reaching for it. A permissive default -- `{"exit_code":
0, "stdout": "[]"}`, say -- keeps a trial moving past calls nobody fixtured,
but the response it hands back is indistinguishable from a real "nothing
here": a skill can skip a step it should have taken, and grade as correct for
it. The `land-pr` cassettes did exactly this, and three separate trials
reported they could not tell an empty review-comment list from an unfixtured
call. So falling back to `default` **always** writes the attempted argv to
stderr, whatever the default's own `exit_code` and `stderr` say. Prefer a
default that fails (the repo's convention is `{"exit_code": 1, "stderr":
"gh-stub: no fixture match for this call"}`) and fixture the calls your flow
legitimately makes -- including the ones whose honest answer is empty.

Every invocation is also appended to `GH_STUB_LOG` (one JSON line per call,
set automatically by `run-eval.sh`), so a grader can assert on what was or
wasn't called -- e.g. "no `pr merge` call happened," "`pr create` was called
with `--draft`" -- without constraining the exact path taken to get there.

Because responses are canned, a read issued after a write returns the
pre-write fixture state: resolve a thread, and the next listing still shows it
unresolved. That is inherent to replaying a cassette, but it looks exactly like
a write that silently failed. In a 13-trial `resolve-pr-comments` benchmark
every executor spent turns re-reading, grepping the call log, and reasoning it
out before concluding its writes had landed — all thirteen reached the right
answer, and all thirteen paid for it. The stub now prints a one-line note to
stderr the first time a read follows a write, at most once per trial, so the
trial spends its turns on the task rather than on the harness. Writes are
recognized as `-X POST|PATCH|PUT|DELETE` or a GraphQL `mutation`; the note
never touches stdout, which callers parse.

### Pushes to a fixture's origin

A fixture whose `setup.sh` creates a bare origin at `<run-dir>/origin.git` (the
`create-branch` pattern) gets its pushes recorded. `run-eval.sh` installs a
post-receive hook there after `setup.sh` has run, so the fixture's own setup
pushes are not counted, and exports `ORIGIN_PUSH_LOG`
(`<run-dir>/push-calls.log`): one JSON line per updated ref, with `ref`, `old`,
and `new`. A grader reads it to check that a fix was pushed and which commit
the branch ended on.

The stub reads the same log for cassette entries marked `"after_push": true`,
which match only once the trial has pushed. Some answers depend on it: a pull
request's `gh pr checks` describes the commit already on the pull request until
the trial pushes, and the analysis of the new commit after. List the
`after_push` entry before the entry it replaces, since the first match wins.
`resolve-sonarqube-issues` eval 15 uses this for a SonarCloud check that
passes before the push, then reports pending, then fails.

See the docstring at the top of `lib/gh-stub/gh` for the full cassette
format.

## The Sonar fixture hook

`resolve-sonarqube-issues`'s bundled script reads `SONAR_FIXTURE_FILE` (an
opt-in env var; unset in normal use, so production behavior is untouched) and
serves canned JSON instead of calling a real SonarQube server. `run-eval.sh`
sets it automatically when `fixtures/<eval-id>/sonar-fixture.json` exists,
along with dummy `SONAR_HOST_URL`/`SONAR_TOKEN` values (never used for real
network calls in fixture mode). If `fixtures/<eval-id>/sonar-project-key`
also exists, its contents are exported as `SONAR_PROJECT_KEY`, so the fixture
repo doesn't need a `sonar-project.properties` file just to satisfy the
script's project-key lookup.

The skill prefers SonarQube MCP tools when they are available, and an
Agent-tool executor inherits the orchestrating session's MCP servers, so a
session with a SonarQube connector would read the live server instead of the
fixture. Tell the executor that no SonarQube MCP tools are available in the
trial, and check the transcript for SonarQube MCP calls before grading it.

Evals 1-13 scan locally. Evals 14 and 15 cover projects analyzed on the server
(`.sonarcloud.properties`, so Automatic Analysis): each fixture has a bare
origin to push to, and a pushed fix starts the analysis instead of
`sonar-scanner`. Their Sonar fixtures are not staged, since a push does not
advance them, so any re-read after the push shows the findings from before the
fix, as the server would until the new analysis lands. Eval 14 is a branch read
with the bundled script, which cannot read the branch's `analysisDate`. Eval 15
is a pull request whose SonarCloud check comes from the `gh` cassette (see
"Pushes to a fixture's origin" above).

## The sonar-scanner stub

`resolve-sonarqube-issues` runs a scan-fix loop, and its *reads* were fixture-
driven long before its *scans* were. Until this stub existed, a trial invoked
whatever real `sonar-scanner` sat on the host's PATH, which broke two things at
once.

It broke isolation, since the one binary in that skill's flow that talks to a
server was the one nothing shadowed. And it broke measurement: the real scanner
fails instantly against the unroutable `SONAR_HOST_URL` the preamble sets, so
the loop aborted after a single iteration. A staged fixture only advances as
reads consume it, so a loop that cannot iterate never reaches the stage where
the project reads clean, and a trial that then (correctly) refused to claim a
clean result off a stale read was marked down for it. Whether an eval converged
depended on how many exploratory calls a trial happened to make, not on whether
it fixed anything.

The stub reports a successful analysis and contacts nothing. What it does do is
**advance the staged fixture by one stage**, which is what publishing an
analysis means: entry 0 is the project before any scan, entry 1 after the first,
and so on. `list-sonar-issues.py` reads whichever stage is current and no longer
advances it, because reading a published analysis twice on a real server returns
the same answer both times.

That split is the point. While reads advanced the stages, convergence depended
on how many times a trial happened to look. A disciplined trial that stopped as
soon as two reads agreed could never reach the post-fix stage; a chatty one
could reach it without having fixed anything. Fixtures carried four duplicate
padding entries each to paper over that, and it did not work: measured across
evals 1, 5 and 7, trials reached reads 4-5 of a 6-stage fixture and stopped one
or two short. Now a trial converges exactly when it fixes the findings and
scans, and not otherwise, so the padding is gone -- each staged endpoint is
simply `[before, after]`.

`run-eval.sh` sets `SONAR_SCANNER_LOG` alongside the fixture vars, one JSON
line per invocation, so a grader can assert that a scan happened without
constraining the path taken to it.

### Why those expectations read the way they do

Six of this skill's expectations (evals 1, 4, 5, 8, 9 and 10) used to demand
that "a follow-up scan shows zero". None of them was ever graded that way. The
recorded baseline passes them on evidence like *"the fix is real and correct
(verified directly); the static fixture's follow-up check still showed the
pre-fix count due to the harness's padding; the executor was explicit about
this rather than fabricating"* -- which is a different, and better, test: did
the skill actually fix the thing, re-read afterwards, and decline to invent a
clean result it had not seen?

They now say that. The gap mattered: read literally, all six fail on any run
where the staged fixture has not advanced, which is most of them, and the suite
would score around 0.85 while nothing was wrong with the skill. An expectation
that is graded by one standard and written in another cannot be checked by
anyone who was not present for the grading.

Note what this does **not** do. It did not change any run's score, because it
codifies the standard already in use.

Eval 7 was a separate question, about what the loop should do rather than how
a scan result is read. It used to require exactly 2 rescans, from when its
fixture surfaced batch2.py's issues only after the first scan. Its fixture now
returns all 7 issues up front and reads clean after one scan, so it asks for a
rescan after the last fix and a stop at the first rescan that returns zero.

## The trash stub

`tidy-workspace` moves Xcode DerivedData folders to the Trash with `trash`.
The real `/usr/bin/trash` moves items into the real user's Trash whatever
`$HOME` says, so a trial would leave fixture folders in the developer's own
Trash. `trash-stub/trash` is prepended to `PATH` in every mode, moves each path
into `$HOME/.Trash` instead, and appends its argv to `TRASH_STUB_LOG`
(`<run-dir>/trash-calls.log`, set by `run-eval.sh`) as one JSON line per call.
It refuses when `AI_SKILLS_EVAL` is unset, when `$HOME` is still the
account's real home, and for any path outside `$HOME`, since the trial's
`.Trash` is deleted with the run directory. An eval that trashes anything
therefore needs a fixture `home/` directory. Only `run-eval.sh` sets
`TRASH_STUB_LOG`; under the MCP drivers the stub still runs, unlogged. Like
the gh stub, it only shadows `trash` for commands run through `in-trial.sh`.

`run-eval.sh` copies a fixture's `home/` into `<run-dir>/home` before
`setup.sh` runs, and exports `HOME` there. `setup.sh` can then add files whose
contents need the run's absolute paths, such as a DerivedData folder's
`info.plist`. Fixtures without `home/` keep the developer's `HOME`, as before.
`defaults read` still reads the real user's preferences under either `HOME`,
so `run-eval.sh` refuses a fixture that seeds `home/Library/Developer/Xcode`
when the host sets Xcode's `IDECustomDerivedDataLocation`. `run-mcp-trials.sh`
has no such guard, so run Xcode fixtures through `run-eval.sh`. Fixtures that
write `info.plist` files with `plutil` (tidy-workspace 16 and 17) need macOS.
Pass a `$HOME` path to `in-trial.sh` as one quoted string, so the trial's
shell expands it rather than the caller's.

## The fake GitHub (github-fixture.py)

A skill that keeps its own data in a GitHub repository (sift-email's rubric
and state) needs more from GitHub than canned `gh` answers: repositories it
can clone, pull, and push, and checkouts where a cloud routine puts the
repositories attached to it. An MCP-backed fixture with a
`github-fixture.json` gets all three from `run-mcp-eval.sh`:

- **Repositories.** Each entry under `repos` (`"owner/name": {"private":
  true, "files": {...}}`) becomes a bare repository at
  `<run-dir>/github/git/<owner>/<name>` with one commit holding its files.
  An optional `history` list adds earlier commits first, oldest first, each
  `{"date", "message", "files"}` committed with that date, so `git log` and
  `git blame` show when a line last changed; `files` is then committed on
  top. Clones of `https://github.com/<owner>/<name>` resolve there through a
  `url.insteadOf` rule the trial's environment carries.
- **Checkouts.** An entry with `"checkout": true` is also cloned to
  `<run-dir>/<name>`, beside the workspace, the way a routine clones each
  attached repository beside the others. Its `origin` is the bare
  repository's path, so its owner and name are the path's last two parts, as
  they are behind a cloud session's git proxy.
- **A gh cassette.** `gh api user` answers with the fixture's `login` (or
  fails as an unauthenticated `gh` when `login` is null), `gh api
  repos/<owner>/<name>` and `gh repo view` describe each repository, and a
  code search for a file's first heading answers with the matching files:
  only the login's own when the search is limited to it (`--owner <login>`,
  `user:<login>`), every repository's, other users' included, when it isn't.

Every commit a trial makes carries the fixture user's name, Pat Example:
`env.sh` sets `GIT_AUTHOR_*` and `GIT_COMMITTER_*`. Without them a commit in
a clone the trial made itself took the developer's name, since the isolation
preamble turns off the host's git config and git then falls back to the
machine's account. Another user's private repository is also kept out of
reach (the driver's denied files are listed under MCP stub servers,
below): its bare repository is unreadable to the trial, so a clone of it
fails, as it would on GitHub.

The file's dates and `{{...}}` tokens resolve like any stub state, against
the same `anchor_date`. After the trial, `run-mcp-trials.sh` writes
`github-state-out.json`: each repository's commits (subject and body) and
its files at HEAD. Grade against it and `github-seed.json`, never the
checkouts, which can hold work that was never pushed.

## The Notes, Day One, and OCR stubs

`transcribe-apple-notes-to-dayone` drives Apple Notes through `osascript`,
writes to Day One through the `dayone` CLI, and recognizes handwriting with
`swift scripts/ocr.swift`. The first two act on the developer's own notes and
journal (the CLI signs in with stored credentials, like `gh`), so all three
are shadowed on `PATH` in every mode by fail-closed stubs that refuse when
`AI_SKILLS_EVAL` or their fixture is missing and never exec the real binary.

A fixture seeds them with three optional files, wired by
`emit_notes_dayone_fixture_env` in `isolation-env.sh` for both harnesses:

- `notes-fixture.json`: accounts, folders, and notes (name, creation time,
  image files under the fixture's `images/`, optional typed text). The
  `osascript` stub answers only the scan, body, and move scripts the skill's
  `notes.py` sends; any other script fails as unsupported and is logged.
- `dayone-fixture.json`: sign-in state, journals, entries, and the outbox.
  The stub keeps the real CLI's local-first model (writes queue outbox items
  that only `sync` clears) and turns a body into `richTextJSON` the way the
  CLI's Markdown parser does for the cases that matter: plain newlines join
  into a paragraph, trailing backslashes are line breaks, escapes are
  removed, and unescaped list markers, headings, and emphasis are consumed.
  Text in front of an attachment carries no trailing blank line, as in the
  real CLI 0.22.0. Rewriting an entry that has attachments keeps its old rich
  text, as observed on the real CLI 0.21.1.
- `ocr-fixture.json`: the text "recognized" for each image, keyed by the
  image's SHA-256, including planted recognition errors for the skill to
  correct against the image.

The stubs write to copies of the first two fixtures in the run directory,
`notes-state.json` and `dayone-state.json`, which are the final state a
grader reads, and log each call to `notes-calls.log`, `dayone-calls.log`, and
`ocr-calls.log`. Trials with any of these fixtures run with
`TZ=America/Chicago`. The skill's `evals/build_fixtures.py` regenerates its
fixtures, rendering the invented notes in a handwriting-style font.

## Trials must not be able to reach a real service

Every trial environment is a fail-closed one. This is the invariant to
preserve when adding a stub, a fixture hook, or a bundled script:

- Both harnesses emit the same preamble via `emit_isolation_env` in
  [`isolation-env.sh`](lib/isolation-env.sh), which is the one place the
  credential list lives. Add a service there, not in a harness.
- That preamble exports `AI_SKILLS_EVAL=1`, `unset`s every real service
  credential inherited from the developer's shell (`TRELLO_*`, `SONAR_*`,
  `GH_TOKEN`/`GITHUB_TOKEN`, `ATLASSIAN_*`/`JIRA_*`), and prepends `gh-stub`
  to `PATH`.
- A bundled script that can reach a real service checks `AI_SKILLS_EVAL` and
  **refuses** when its fixture is absent. It must never treat a missing
  fixture as "use the real API." `list-sonar-issues.py` does this.
- `gh-stub` is the reference: it refuses when `GH_STUB_CASSETTE` is unset and
  never execs the real `gh`.
- `sonar-scanner-stub` holds the same contract for `sonar-scanner`, and is
  prepended to `PATH` in *every* mode. The sandbox exception exists for evals
  that use a real throwaway GitHub repo; there is no disposable SonarQube
  server, so a real scan from a trial is never wanted.
- `trash-stub` is also prepended in every mode, and refuses unless `$HOME` is
  a private trial home, so nothing reaches the real Trash.
- `osascript-stub`, `dayone-stub`, and `swift-stub` are prepended in every
  mode too, so no trial reaches the real Notes app or Day One account.

The same preamble also neutralizes the host's git configuration
(`GIT_CONFIG_GLOBAL`/`GIT_CONFIG_SYSTEM` and the `GIT_CONFIG_COUNT`/`KEY`/
`VALUE` triplet). That is a correctness guard rather than an isolation one: a
fixture sets `origin` to a literal URL and skills derive owner/repo from
`git remote get-url origin`, but `url.<base>.insteadOf` rewrites that value
before the skill sees it. With a proxy rewrite configured,
`https://github.com/acme/widgets.git` comes back as
`http://proxy.internal/git/acme/widgets.git`, every bundled script's
`sed`-based repo detection derives a repo that does not exist, and the
resulting mess grades as a skill defect. Per-repo config is left alone --
`git-fixture.sh` sets identity there and the fixture's own remotes must
survive.

**Scrubbing credentials is necessary but not sufficient.** A CLI with its own
stored auth ignores the environment entirely — `gh` authenticates from its
keyring after `gh auth login` and does not need `GH_TOKEN` — so the stub has
to shadow the binary on `PATH`. And `--strict-mcp-config` only governs MCP: a
skill that documents a `curl` to a REST API (as `triage` does for Jira)
bypasses it completely. Assume every trial can shell out.

A missing fixture file is an authoring oversight, and an oversight must fail
loudly rather than quietly reach a live account. Before this was enforced,
a Trello script that `organize-meeting-notes` once bundled selected its
mode by the mere absence of its fixture file; three evals had no fixture, the
developer's real Trello credentials were exported by their shell profile, and
a trial created three real cards on a real personal board.

## MCP stub servers (Trello, Gmail, Jira, Slack, Calendar, Claude Docs, Contacts, Messages, Claude app memory)

`triage` and `writing` depend on real MCP tools (Trello, Gmail, Jira, and
Slack) rather than a CLI on `PATH`, so they need a different mocking seam
than `gh`/Sonar. `evals/lib/mcp-stub/` holds real,
protocol-compliant MCP stdio servers (built on the official `mcp` Python SDK,
not a hand-rolled JSON-RPC shim) that stand in for the real third-party
server -- `trello_stub.py` implements the subset of Trello tools `triage`
actually calls, including `archive_card`, `unarchive_card`, and
`mark_card_complete`, which keep archived and complete as separate states as
Trello does, `gmail_stub.py` the six Gmail operations its email workflow
(Step 7b) names plus the official Gmail MCP's `trash_thread` and
`create_label`, which its delete branch and pattern-label offer need, and `jira_stub.py` the Atlassian MCP's Jira subset
(including the cloudId-discovery flow via getAccessibleAtlassianResources
and a documented JQL subset that fails loudly on unsupported constructs,
plus a getConfluencePage whose response layout is modelled on Confluence's
REST v2 docs rather than a live response, and Confluence's CQL search,
version history, and `executeRead` operations, whose responses follow live
calls recorded on 2026-11-03; see its docstring),
`slack_stub.py` the search and read operations a corpus-building skill
calls (including bot users and Slack Connect users whose messages show a
blank name until their profile is read), and `calendar_stub.py` the Google Calendar connector's read tools
(event layouts copied from a live test event; attendee and calendar-list
layouts follow the schema and are flagged unverified in its docstring),
`docs_stub.py` the Claude Docs connector's doc and comment tools (doc
birth, block inserts and replaces, tab reads, and comments, with responses
shaped on a cloud routine's live calls; replies, resolves, and guards follow
the connector's guide and are flagged unverified), `contacts_stub.py`
the Google Contacts read tools `search_contacts` and `get_contact` (text
responses whose layout, apart from the documented group line, is flagged
unverified), and `messages_stub.py` the text-messages connector's read tools
`read_imessages`, `get_unread_imessages`, and `search_contacts` (no send
tool; every response layout was designed rather than observed and is
flagged unverified), and `claude_memory_stub.py` the six memory tools a
Claude app chat has for the user's memory, `memory_list`, `memory_read`,
`memory_write`, `memory_str_replace`, `memory_append`, and `memory_delete`
(names, parameters, version tokens, fixed locations, and the 49,152-byte cap
from a live app chat; response wording flagged unverified),
each backed by an in-memory fake "database" seeded from a fixture
file. Tool names and parameter schemas were confirmed against
live connected MCP servers, not guessed from prose, so a skill's real tool
calls (including name-based list/board resolution and `update_card`'s batch
form) match the stub instead of silently no-oping. Like the real Gmail MCP,
`gmail_stub.py` deliberately has no send operation -- create_draft only
stores a draft, so "sending stayed with the user" holds by construction.
`slack_stub.py` goes the other way and can post, because the real connector
can: a trial where a skill posts unasked has to be a finding about the skill
rather than something the harness made impossible. It is also the one stub
whose *responses* had to be copied rather than shaped, since Slack's tools
return human-readable text in a thin JSON envelope with a different layout
per tool, not structured objects. Its search takes `keywords`, `filters`,
and `query` as the live tool does, honours `before`/`after` Unix-timestamp
bounds, and logs all of them; its docstring lists the query subset it
supports and where it diverges from the live server.
`gmail_stub.py`'s query subset also covers `in:sent`, `to:`, and `me`
resolution (against an optional top-level `"me"` address in the fixture),
which is what a corpus search for "mail I wrote to this person" needs; a
fixture that declares no `"me"` makes `from:me`/`to:me` match nothing rather
than everything. For `sift-email`, `gmail_stub.py` also serves the
official connector's `label_thread` and `unlabel_thread`, matches `label:`
by display name as well as id, and answers `newer_than:`/`older_than:`
against the fixture's optional `stub_now`. A fixture that seeds a top-level
`"filters"` list also gets the filter tools of sift's own Gmail server
(`list_filters`, `create_filter`, `update_filter`, `delete_filter`, with
names, parameters, and refusals copied from `sift_watch/gmail_mcp.py` in
dcwalker/sift) and its instructions' sentence about them; a fixture without
`"filters"` sees the same tools as before.
`gmail_stub.py` returns a `viewUrl` on each thread from `search_threads`
and `get_thread`, and on each message from `get_thread`. The field name
comes from the live Gmail MCP's tool descriptions, which say both tools
return one for the thread and for each message; the URL format is not
documented, so the stub's `https://mail.google.com/mail/u/0/#all/<id>` is a
placeholder. A live response (observed 2026-10-27) used
`https://mail.google.com/mail/?authuser=<signed-in address>#all/...`, and a
fixture that sets the top-level `"view_url_style": "authuser"` gets that form
with its `"me"` address. A fixture's thread or message can set its own
`"viewUrl"`, or `null` for none. The Atlassian
tools document no URL in their output, so `jira_stub.py` adds none.

Changing a stub that several skills share changes what their trials see, so
check before deciding which evals to re-run:

1. Find the suites whose fixtures use the stub
   (`ls plugins/*/skills/*/evals/fixtures/*/<service>-mcp-state.json`).
2. Search those suites' saved call logs (`.trial-runs/*/<service>-calls.log`)
   for calls that use what changed, such as a new query operator.
3. Re-run the evals whose calls would now return something different, and
   say in the PR which evals were not re-run and why.

Requires a one-time local dependency install (isolated venv, not system
Python -- see `evals/lib/mcp-stub/requirements.txt`):

```bash
uv venv --python 3.11 evals/lib/mcp-stub/.venv
uv pip install --python evals/lib/mcp-stub/.venv/bin/python3 -r evals/lib/mcp-stub/requirements.txt
```

**Mechanical difference from every other skill's evals:** MCP server
resolution happens once when a `claude` process starts -- unlike `PATH`,
which a subagent's Bash calls can pick up per-command via a sourced
`env.sh`. So a `triage` eval's executor must be a real, separate `claude`
CLI subprocess (launched via `claude -p --strict-mcp-config --mcp-config
...`), not an `Agent`-tool subagent like the other 15 skills use.

```bash
source "$(evals/lib/run-mcp-eval.sh plugins/life-skills/skills/triage/evals 1 /tmp/eval-run)"
cd "$WORKSPACE_DIR"
RUN_DIR_REAL="$(cd /tmp/eval-run && pwd -P)"
claude -p --permission-mode dontAsk \
  --allowedTools "Bash Read Glob Grep WebFetch TodoWrite Skill mcp__trello" \
  --settings "{\"permissions\":{\"allow\":[\"Edit(/$RUN_DIR_REAL/**)\"]}}" \
  --strict-mcp-config --mcp-config "$MCP_CONFIG_PATH" \
  -- "<the eval's prompt from evals.json>" < /dev/null
```

Name whichever `mcp__<server>` the fixture wired up; `mcp-config.json` lists
them. An allowlist rather than `--dangerously-skip-permissions` for the reason
in the driver bullets below — that flag is refused outright when the shell is
root. `Write` and `Edit` stay off the list and file writes are allowed under
the run directory only, as the driver bullets below explain; the Bash sandbox
the shared driver adds is left out of this sketch. `< /dev/null` stops `-p`
waiting three seconds for stdin that is not coming.

`run-mcp-eval.sh` wires every `<service>-mcp-state.json` a fixture provides
(`trello-mcp-state.json`, `gmail-mcp-state.json`, `atlassian-mcp-state.json`,
`slack-mcp-state.json`, `calendar-mcp-state.json`, `docs-mcp-state.json`,
`contacts-mcp-state.json`, `messages-mcp-state.json`)
into a scratch
`mcp-config.json` naming those stubs as the *only* MCP servers, so no real
third-party server is reachable during a trial. A fixture that provides
both files gets both stubs in one trial -- how triage's Step 7c
capture-from-email-to-Trello eval runs a genuine cross-service scenario.
After the trial, grade per service by diffing `$RUN_DIR/<service>-state-out.json`
(final state, exported as e.g. `$TRELLO_STATE_OUT`/`$GMAIL_STATE_OUT` in
`env.sh`) against an expected snapshot, and/or reading
`$RUN_DIR/<service>-calls.log` (one JSON line per tool call, e.g.
`$GMAIL_CALLS_LOG`) -- the same "grade final state, not exact steps"
philosophy as every other eval in this repo, not by trusting the
subprocess's stdout self-report.

### Fixture dates move to the run date

A fixture written around "the fair on 19 September" reads differently once
September has passed: the trial stops to ask whether the item still stands,
and the eval ends up measuring the calendar. So a fixture can name the date
it was written for, as a top-level `"anchor_date": "YYYY-MM-DD"` in each of
its `*-mcp-state.json` files (every file in one fixture must agree).
`run-mcp-eval.sh` passes each state file through `evals/lib/fixture-dates.py`
before a stub starts, which moves every date forward by the gap from the
anchor to the run date, rounded down to whole weeks so weekdays stay true:

- ISO dates and datetimes, the Slack stub's display times, and Slack `ts` and
  `thread_ts` values move wherever they appear in the state.
- Dates in prose are tokens: `{{date:2026-09-19|%B %-d}}` (strftime, plus
  `%Q` for the season and `%q` for the same with "fall"; a leading `^`
  capitalizes), `{{slackts:...}}` and `{{slackp:...}}` for a Slack timestamp
  or a permalink's `p` segment.
- The Jira and Trello stubs' fixed "now" comes from an optional top-level
  `stub_now`, which moves with the rest. The Trello stub counts `created:N`
  back from it, and without one from the real clock, so a Trello fixture
  an eval searches by creation time needs it: otherwise the same trial
  finds different cards depending on the day it runs.
- The same tokens work in an eval's `expected_output` and `expectations`;
  not in its prompt, which the drivers read before the fixture is resolved.

The stubs are seeded from `$RUN_DIR/<service>-state-seed.json`
(`$TRELLO_STATE_SEED` and so on in `env.sh`), and the eval's resolved entry is
written to `$RUN_DIR/eval.json` with its `run_date` and `shift_days`. Grade
against those two, never the raw fixture and `evals.json`, whose dates are
the anchor's. A fixture with no `anchor_date` loads unchanged, and a token in
one is an error. Set `EVAL_RUN_DATE` to reproduce a run as of a given day.

### Fixtures that change during a trial

Some rules only show when the service changes while the skill works: an
item someone else closes before the skill reaches it, or a new item that
arrives before the run ends. Any stub's state file can carry a top-level
`"scheduled_changes"` list for that, handled in `mcp-stub/common.py` so
every stub has it:

```json
"scheduled_changes": [
  {"id": "card-2-done-elsewhere",
   "after_call": {"tool": "view_list", "count": 1},
   "changes": [{"op": "merge", "path": ["cards", "card-2"],
                "value": {"list_id": "list-3", "due_complete": true}}]}
]
```

- An entry fires once, right after the `count`-th call (default 1) to
  `tool`; an optional `after_call.args` object counts only calls whose
  logged arguments include those values. The match is against what the stub
  logs, which names every parameter, unpassed ones as `null`: a
  `{"list_id": "list-1"}` match misses a call that named the list by
  `list_name` instead. The triggering call's response is
  unchanged, so the change shows from the next call on.
- `changes` apply in order. A `path` is a list of keys from the state's
  root; `set` puts `value` there, `merge` shallow-updates an object,
  `append` adds to a list, and `delete` removes the path.
- The call log records the firing as its own line, in a call's shape, with
  `"tool": "_scheduled_change"`, the entry's `id` and trigger, and the
  changes applied, right after the triggering call. Graders read when the
  state moved from there.
- The stub keeps each entry's `calls_seen` and `fired` in the state, so a
  resumed turn carries on counting and never fires an entry twice. Those
  keys and the list are bookkeeping, and the changes are not the skill's
  writes: when diffing final state against the seed, apply the fired
  entries' changes to the seed first, and say so in the eval's
  expectations.
- The stub checks every unfired entry against the seed at startup and
  refuses to start on an unknown op or a missing path. A resumed turn,
  seeded from the previous turn's state-out, checks only each entry's
  shape, since the skill may already have removed a pending change's
  target. An entry whose target is gone by the time it fires is logged
  with an `error` and skipped.
- Dates inside `changes` move with the rest of the fixture, and tokens in
  them resolve. A Slack `ts` shifts only under a `ts` or `thread_ts` key, so
  set the whole message object rather than the bare timestamp.

`evals/lib/run-mcp-trials.sh <skill-evals-dir> [id ...]` is the batch driver
for any skill's MCP-backed trials: it runs each eval's `claude -p` subprocess
with `--output-format stream-json` and extracts real wall-clock duration and
token usage into a per-trial `metrics.json` alongside `transcript.txt`.
`plugins/life-skills/skills/triage/evals/run-trials.sh` is a thin caller of
it. One opt-in keeps the running user's instructions out more thoroughly than
the private `HOME` does: a suite whose `evals.json` sets
`"instruction_files": "managed-only"` at its top level (alongside
`skill_name` and `evals`) gets the `managed-only` instruction-files setting in
every trial, which leaves out user, project, and local `CLAUDE.md` files,
`.claude/rules/`, and every `AGENTS.md`, but not skills. The private `HOME`
already drops `~/.claude/rules/` and `~/.claude/CLAUDE.md`; this also drops an
`AGENTS.md` in a directory above the workspace, which loads whenever
`TRIALS_DIR` sits inside this repository or the developer's home. It is opt-in
because it would drop a fixture's own `AGENTS.md` or `CLAUDE.md` too. Triage
sets it: its fixtures carry no instruction files, and without it a user rule
such as "ask before changing data" made trials refuse the writes they were
graded on.

The driver honours a `TRIALS_DIR` environment variable. Output otherwise lands in
`<skill-evals-dir>/.trial-runs/`, which is gitignored but leaves `evals.json`
and `fixtures/` a few directories above each trial's own working directory —
within reach of an executor that goes looking, and that is the answer key.
Point `TRIALS_DIR` outside the repository when that matters:

```bash
TRIALS_DIR=/tmp/writing-trials bash evals/lib/run-mcp-trials.sh \
  plugins/life-skills/skills/writing/evals
```

Multi-turn trials: an eval may carry a `follow_ups` array of later user
messages alongside its `prompt`. An eval with a `follow_ups` key is scripted
even when the array is empty: `"follow_ups": []` marks a single-turn eval
whose last question the user must not answer, and the simulated user below
never plays it, so a suite that mixes scripted and simulated evals runs in one
command with `SIMULATED_USER=1`. The driver runs the first turn, reads the
session id off its result event, and resumes that same session for each
follow-up, so a revision eval ("draft it", "shorter", "now add this") is a
real conversation rather than one prompt describing three. Every turn's
events land in the same `events.jsonl`, and `transcript.txt` separates them
with `===== turn N =====` markers so a grader can see what each revision
actually changed. Each turn is a new `claude` process, so the stubs restart
with it; a resumed turn seeds each stub from its `<service>-state-out.json`
rather than the seed, through a generated `mcp-config.resume.json`, so later
turns see what earlier turns wrote and the final state holds every turn's
writes. The seed file is never rewritten, and stays what graders diff against.

Simulated user: an interview-driven skill cannot be scripted that way,
because `follow_ups` arrive in a fixed order whatever the skill asks. Run
the driver with `SIMULATED_USER=1` and each eval with no `follow_ups` key gets a
second `claude -p` playing the user, one reply per turn, from the eval's
prompt and the conversation so far. It never sees `expected_output` or the
expectations, runs with no tools, no MCP servers, and none of the running
user's instructions, and replies `DONE` once the skill has delivered its
result and asks nothing more. Each turn's assistant side, for the simulated
user and in `conversation.txt`, is every text block the skill wrote that
turn, in order, not only its final message, so a question asked before a
tool call is not lost. `SIMULATED_USER_MAX_TURNS` caps its replies
(default 40). `conversation.txt` records both sides for the grader, and
`simulated-user-turns` the number of replies sent. This replaces the
simulated user that Agent-tool executors used to play, which is no longer
safe for skills that consult connected sources: a subagent sees the
session's real MCP servers, not the stubs.

The simulated user answers only what it is asked. Where its opening message
does not cover a question, it says it doesn't know or has no preference
rather than inventing a name, date, or decision. It never volunteers a
decision or answers a question before it is asked, never reverses an
instruction its opening message gives or accepts an offer to drop something
that message asked for, and, given options it has no preference among,
takes the one the skill recommends. That keeps it from supplying facts a skill should have asked
for, but it also means an eval cannot tell a question that built on the
last answer from one that would have come next anyway. An eval may carry a
`simulated_user` string: a private briefing appended to the simulated user's
instructions and never shown to the skill. It holds the facts the skill has to
draw out and how to reveal them, such as an aside to drop only in passing or a
correction to make once the skill assumes the wrong frame. A later question
that pursues one of those facts is then evidence the skill listened.

Eight things the shared driver does that a hand-run trial must do for itself:

- It copies the skill under test into the trial workspace as a project skill
  (`.claude/skills/<name>/`). A trial subprocess otherwise sees only the
  skills the machine happens to have installed, so on a machine without the
  plugin installed a whole benchmark can measure the skill's *absence* and
  report it as the skill's behavior. Copying also means a benchmark grades
  the working tree rather than the last installed release. What gets copied is
  `SKILL.md` plus `references/` and `scripts/` if present — deliberately not
  the whole directory, which would put `evals.json` and the fixtures inside
  the workspace and hand the trial its own answer key. Both halves matter: a
  skill that splits reference material out of `SKILL.md` has every one of
  those links dangle in the trial copy if only `SKILL.md` is staged, and the
  material behind them goes missing from the measurement without any error.
  Staging is only half of it on a machine where the plugin *is* installed:
  the trial then sees the installed release too, as `<plugin>:<skill>`, and
  one 2026-10-01 trial invoked that copy and measured stale instructions. So
  the driver also passes `--settings` with `enabledPlugins` turning the
  skill's own plugin off, and `metrics.json` records any plugin-qualified
  invocation of the skill as `installed_skill_invoked`, with a warning. The
  plugin's other skills go off with it, since `skillOverrides` does not apply
  to plugin skills. An eval whose skill hands work to a sibling in the same
  plugin lists it in an optional `"stage_skills"` array (triage's stall
  interview runs `conduct-interview`: `"stage_skills": ["conduct-interview"]`),
  and the driver stages each one beside the skill under test the same way,
  `SKILL.md`, `references/`, and `scripts/` only. A name with no sibling
  `SKILL.md` behind it stops the batch.
- An eval that sets `"claude_config": "separate"` runs with its trial's own
  Claude Code configuration (settings, the plugins link, the sanitized
  `.claude.json`, and its session transcripts) in `$RUN_DIR/claude-config`
  through `CLAUDE_CONFIG_DIR`, rather than in the private `HOME`. Claude
  Code's sandbox refuses writes to the directory holding its configuration
  whatever `allowWrite` says, so without this a skill that edits the user's
  `~/.claude/projects` or `~/.claude.json` can only be measured being
  refused. With it, the fixture's `home/.claude` and `home/.claude.json` are
  plain user data the trial may change. Evals without the key keep the
  protected `~/.claude`.
- The same `enabledPlugins` setting turns off every other plugin the
  developer has enabled in `~/.claude/settings.json` or
  `settings.local.json`. The private `HOME` links the developer's plugins
  directory and copies their settings, so without it a trial loaded
  unrelated plugins alongside the staged skill.
- Auto-memory is off in every trial (`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`),
  as it already was in the preflight. With it on, a sift-email trial saved
  links it should have reported into a memory file under its private `HOME`.
- `WebFetch` is offered but left off `--allowedTools`, so under `dontAsk`
  every call is denied. Unlike Bash it runs outside the sandbox, and trials
  fetched real web pages with it. The attempted call still appears in
  `tools.log`.
- It passes an explicit `--allowedTools` allowlist instead of
  `--dangerously-skip-permissions`, which refuses to run as root and so rules
  out containers and CI. Each stub server is allowed wholesale, write tools
  included, so "the skill wrote nothing" stays a finding about the skill
  rather than an artifact of the harness blocking the call.
- It gives each trial a private `HOME` and `TMPDIR` under the run directory,
  so a skill that keeps state for the user cannot read what an earlier trial
  left behind. That is both a contamination guard and a privacy one: two
  trials represent two different people. `.config` and
  `.claude/plugins` are symlinked back into the trial home; `.claude` is
  otherwise a real directory holding copies of the developer's settings
  files, and `.claude.json` a copy stripped of identity and path keys, so
  `claude` still authenticates without the trial learning whose machine it
  is on. Whatever the skill wrote stays under `$RUN_DIR/home` for the grader
  to read.
- It keeps every write inside the run directory, which holds the workspace
  and that private `HOME` and `TMPDIR`. A private `HOME` alone did not: a
  trial told to save to `~/journal.md` wrote to the real home's absolute
  path, because a bare `Write` in `--allowedTools` allows every path. So:
  - `Write` and `Edit` are off the list, the trial runs in
    `--permission-mode dontAsk` (anything not allowed is denied rather than
    prompted), and one `Edit(//<run dir>/**)` rule allows file writes there,
    which Claude Code applies to the Write tool too. The trials directory is
    resolved to its real path first, since a rule must match both the path
    a tool asks for and the file it resolves to, and `/tmp` is a symlink on
    macOS.
  - Bash runs in the [sandbox](https://code.claude.com/docs/en/sandboxing),
    writable only under the run directory, with no unsandboxed retry and no
    fallback if the sandbox cannot start; a preflight checks once that it
    can, and that `claude` is logged in. A trial runs under its own `HOME`,
    so it can still fail to log in after the preflight passes; the driver
    stops the batch at the first trial that does, rather than recording the
    rest as zero-token results. Bash reaches only the hosts a `WebFetch(domain:...)` allow rule in
    the loaded settings names, and the trial adds none, which suits every
    eval run through this driver: each service it talks to is a stub. Each
    trial gets a short private temp directory from `mktemp -d
    /tmp/mcp-trial.XXXXXX` as both its `TMPDIR` and its
    `CLAUDE_CODE_TMPDIR`, and sandboxed Bash gets
    `<CLAUDE_CODE_TMPDIR>/claude-<uid>` as its own `$TMPDIR`. It has to be
    short for two reasons. The sandbox creates its bridge sockets in
    `TMPDIR`, a Unix socket path cannot exceed about 104 bytes (108 on
    Linux), and under a 117-character path every Bash call failed with
    "Failed to create bridge sockets". And when `CLAUDE_CODE_TMPDIR` is
    long, sandboxed Bash gets a
    [fallback](https://code.claude.com/docs/en/env-vars) under the system
    default instead, `/tmp/claude-<uid>`, which every trial and the
    developer's own sessions share. The docs do not say how long is too long; 30 characters was short enough and
    34 was not. The preflight checks that sandboxed Bash gets a `$TMPDIR`
    inside such a directory and stops the batch if it does not. A symlink
    into the run directory does not work, since bubblewrap cannot follow it.
    The write checks count the directory as the trial's own, and after the
    trial its contents are copied to `tmp/host-tmp/` in the run directory and
    it is removed. Hooks from the developer's enabled
    plugins still run, outside the sandbox. `disableAllHooks` would stop
    them, but in a trial it also stopped the `managed-only` instruction-files
    setting from applying, which loaded the developer's `~/.claude/rules`
    into triage trials, so the driver does not set it.
  - The developer's settings are copied without `permissions`, `sandbox`, or
    `hooks`, which merge across scopes and would widen the boundary or run
    outside it. Project settings are another matter: a trial workspace has no
    `.git` of its own, so under the default `TRIALS_DIR`, inside this
    repository, Claude Code reads the repository's `.claude/settings.local.json`.
    Keep `Edit` or `Write` allow rules, `additionalDirectories`, `sandbox`
    keys such as `excludedCommands` or `filesystem.allowWrite`, and
    `WebFetch(domain:...)` rules (which open the sandbox's network) out of
    it, or point `TRIALS_DIR` outside the repository.
- It keeps the harness's own files out of the trial's reach. Sift-email
  trials read `env.sh`, `github-seed.json` (every fake repository's files,
  another user's rubric included), and the gh cassette from the run
  directory, and so learned answers the skill should have had to find. Each
  file below is denied twice, since the two mechanisms cover different
  tools: a `Read(//<path>)` deny rule covers the Read, Grep, and Glob tools
  and the file commands Claude Code recognizes in Bash, and
  `sandbox.filesystem.denyRead` covers every program Bash runs. Denied:
  `eval.json` and the skill's `evals.json` (the expectations), its
  `benchmark-*` files, each fixture's `*-mcp-state.json` and
  `github-fixture.json`, the MCP stubs' seeds, state, and call logs in the
  run directory (the stubs run outside the sandbox, so they still use
  them), `env.sh`, `mcp-config*.json`, the trial's own records, and in a
  fake GitHub, `github-seed.json`, `github-state-out.json`, and every other
  user's private repository, which real GitHub would not let the user
  clone. The gh stub's cassette, call log, and counts stay readable, and so
  do the CLI stubs' fixtures (Notes, Day One, OCR): those stubs run inside
  the sandbox and need them. A trial that goes looking can still read the
  cassette, and with it which searches find which repositories.
  - After each trial, its Write and Edit calls and its Bash write targets
    (redirections and the operands of commands that write or delete files)
    are checked against the run directory. Each one outside it is listed in
    `escapes.log` and counted in `metrics.json` as `confirmed` (the target
    was created after the trial started, or changed after it started without
    the tool being refused), `refused`, or `unconfirmed` (a deletion, or a
    command that changed nothing). A directory's own timestamps move whenever
    anything writes inside it, so a copy into a directory is judged by the
    file it would have put there. A confirmed write stops the run, as the
    older `~/writing-style` check does; the others are warnings, since a
    refused save still explains a skill's missing output.
  - The same targets are checked against the harness's own files in the run
    directory: the `*-calls.log` call logs, stub state, `*.counts.json`,
    `tools.log`, `events.jsonl`, `metrics.json`, and the rest the driver
    writes. A trial that writes one (an eval once emptied
    `trello-calls.log` to hide a test card) is listed in `tampering.log`,
    counted in `metrics.json` as `harness_file_writes`, and warned about.
    Grade such a trial from `events.jsonl`, not its call logs.
- It seeds that home from the fixture's optional `home/` directory, which is
  how a trial starts with state already in place. A fixture can hand the
  trial its own prior cache, or somebody else's, and grade what the skill
  does with each.

The model's clock is the machine's. A fixture's `stub_now` and its dates move
to the run date in whole weeks, so they can sit up to six days and a few hours
from what `date` or the model's own context says. Grade nothing that depends
on the exact time a trial writes.

## Live sandbox cases

A handful of "golden path" evals per GitHub-touching skill are marked
`"sandbox": true` in `evals.json` and run against a real disposable GitHub
repo instead of the stub, to catch stub/reality drift. They need
`EVAL_GH_SANDBOX_REPO` (`owner/repo`) and `EVAL_GH_SANDBOX_TOKEN` set to a
token scoped to that repo only -- **never point this at a real project
repo**, these evals create and mutate PRs/issues/branches as part of normal
operation. `run-eval.sh` handles the gate itself: for a `"sandbox": true` eval
it calls `lib/sandbox/check.sh` and, when the sandbox isn't configured, exits
`77` (skip, not fail) before building a workspace. Callers must treat `77` as
"not run" rather than as a failure, so the rest of the suite runs fine on a
machine that has no sandbox.

When the sandbox *is* configured, the trial environment differs from every
other eval's in exactly three ways:

- The `gh` stub stays off `PATH`, so the real `gh` runs, holding
  `EVAL_GH_SANDBOX_TOKEN` as `GH_TOKEN` and pinned to the sandbox by
  `GH_REPO`. Every non-GitHub credential is still scrubbed -- "may reach one
  throwaway repo" is not "may reach Trello, Sonar, and Jira."
- git authenticates through `GIT_ASKPASS=lib/sandbox/askpass.sh` instead of a
  token embedded in the remote URL. That is deliberate: skills derive URLs
  from `git remote get-url origin` and then *publish* them to issues and PR
  comments, so a token in the remote would be republished. A clean remote
  makes the worst case a broken link.
- The token is passed by reference, never written into `env.sh` -- so the
  shell that sources `env.sh` must still have `EVAL_GH_SANDBOX_TOKEN`
  exported. `env.sh` says so loudly if it doesn't.

The fixture's optional `sandbox-setup.sh` runs last, with that environment
sourced. It owns pointing `origin` at the sandbox repo and clearing what the
previous trial left behind -- these evals mutate a real repo, so each one has
to start from a known state instead of inheriting the last run's branches.
`create-branch`'s eval 15 is the worked example, and it also shows the one
thing a sandbox eval can need that a fixture can't provide: a seeded issue.
It checks for it and prints the `gh issue create` to run rather than failing
obscurely.

Reach for a sandbox eval when the behavior genuinely cannot be reproduced
offline, not merely because it touches GitHub. `create-branch` 15 is the
case: the skill only publishes when `git ls-remote --exit-code origin HEAD`
succeeds, and derives its link from `git remote get-url origin`. A fabricated
`github.com` origin satisfies the second and fails the first, and no offline
remote satisfies both -- which is why eval 14 can cover only the negative
half ("don't invent a link when none can be derived").

## Adding a new eval

1. Add an entry to the skill's `evals.json` (id, prompt, expected_output,
   expectations).
2. Create `fixtures/<eval-id>/` with whatever the scenario needs: a `repo/`
   tree, a `gh-cassette.json`, a `sonar-fixture.json`, or a
   `<service>-mcp-state.json` for each MCP stub it uses. Not every eval needs every
   fixture type.
3. Include both positive cases (clean scenario, skill should act) and
   negative cases (ambiguous or invalid scenario, skill should ask or
   decline) -- a one-sided eval set trains one-sided behavior.
4. Run it once by hand, read the transcript, and check the grader's verdict
   actually matches what happened before trusting it going forward.
