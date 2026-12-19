#!/usr/bin/env bash
# Prepare an isolated environment for one eval trial: a scratch git repo,
# the gh-stub on PATH, and any fixture env vars the skill's bundled scripts
# look for. Does NOT run the skill itself -- the executor is a Claude
# subagent (per skill-creator's model), not a shell process, so this script's
# job ends at "environment is ready" and prints an env.sh to source.
#
# Usage: run-eval.sh <skill-evals-dir> <eval-id> <run-dir>
#
#   <skill-evals-dir>  e.g. plugins/software-development/skills/commit/evals
#                      Must contain evals.json and fixtures/<eval-id>/.
#   <eval-id>          Numeric id matching evals.json and the fixtures/ subdir.
#   <run-dir>          Fresh directory to build the trial in. Created if
#                      missing; must be empty. Delete it when done -- there
#                      is no separate teardown script, it's just rm -rf.
#
# On success, prints the path to <run-dir>/env.sh. Source it before invoking
# the skill:
#   source "$(evals/lib/run-eval.sh <skill-evals-dir> <eval-id> <run-dir>)"
#   cd "$WORKSPACE_DIR"
#
# That is only safe while the trial stays in ONE shell. If each command runs in
# a fresh shell -- an agent driving the trial through a per-call shell tool, a
# CI step per command -- the isolation env.sh installs is gone from the second
# command onward, silently. Use the wrapper this also writes instead:
#   <run-dir>/in-trial.sh git status
#   <run-dir>/in-trial.sh 'git add -A && git commit -m "..."'
# It sources env.sh and cd's to the workspace every time.
#
# Exit 77 means SKIP, not fail: the eval is marked `"sandbox": true` in
# evals.json and the disposable GitHub repo it needs is not configured on this
# machine. Callers must treat 77 as "not run" rather than as a failure -- see
# lib/sandbox/check.sh.

set -euo pipefail

# Some shells print the resolved directory as a side effect of `cd` itself
# (e.g. when CDPATH is set) -- redirect cd's own stdout everywhere below so
# only the explicit `pwd` is captured, not a doubled/newline-joined value.
unset CDPATH
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" > /dev/null && pwd)"
# shellcheck source=isolation-env.sh
source "$SCRIPT_DIR/isolation-env.sh"

if [[ ! -d "$1" ]]; then
  echo "run-eval: no such skill evals dir: $1" >&2
  exit 1
fi
# Resolve to absolute paths up front -- git-fixture.sh cd's into the
# workspace, and a relative path passed through would otherwise be silently
# re-interpreted against the new cwd instead of the caller's.
SKILL_EVALS_DIR="$(cd "$1" > /dev/null && pwd)"
EVAL_ID="$2"
RUN_DIR="$3"

FIXTURE_DIR="$SKILL_EVALS_DIR/fixtures/$EVAL_ID"
if [[ ! -d "$FIXTURE_DIR" ]]; then
  echo "run-eval: no fixture directory at $FIXTURE_DIR" >&2
  exit 1
fi

# A "sandbox": true eval runs against a real disposable GitHub repo instead of
# the gh stub, to catch stub/reality drift. Resolve that before building
# anything: when the sandbox is not configured the trial is skipped outright,
# and there is no point creating a workspace for it.
SANDBOX_EVAL=$(python3 -c "
import json, sys
evals = json.load(open('$SKILL_EVALS_DIR/evals.json'))['evals']
match = [e for e in evals if str(e['id']) == '$EVAL_ID']
print('1' if match and match[0].get('sandbox') else '0')
")

SANDBOX_REPO=""
if [[ "$SANDBOX_EVAL" == "1" ]]; then
  set +e
  SANDBOX_REPO="$("$SCRIPT_DIR/sandbox/check.sh")"
  CHECK_STATUS=$?
  set -e
  if [[ $CHECK_STATUS -ne 0 ]]; then
    # 77 (skip) passes straight through; anything else is a real failure.
    exit $CHECK_STATUS
  fi
fi

# `defaults read` ignores $HOME and reads the real user's preferences. A
# fixture that seeds Xcode state under home/ assumes the default DerivedData
# location; with a custom location set on this machine, the trial would scan
# the developer's real build caches instead of the fixture's.
if [[ -d "$FIXTURE_DIR/home/Library/Developer/Xcode" ]] && \
  defaults read com.apple.dt.Xcode IDECustomDerivedDataLocation > /dev/null 2>&1; then
  echo "run-eval: this machine sets Xcode's IDECustomDerivedDataLocation, so the trial would read real DerivedData; refusing" >&2
  exit 1
fi

mkdir -p "$RUN_DIR"
RUN_DIR="$(cd "$RUN_DIR" > /dev/null && pwd)"
WORKSPACE_DIR="$RUN_DIR/workspace"

# A fixture's optional home/ directory becomes the trial's private HOME, for
# skills that read or clean up state under $HOME (Xcode's DerivedData, for
# tidy-workspace). It is copied before setup.sh runs, so setup.sh can add
# files whose contents need the run's absolute paths. Without home/, HOME
# stays the developer's own, as it always has for these trials.
TRIAL_HOME=""
if [[ -d "$FIXTURE_DIR/home" ]]; then
  TRIAL_HOME="$RUN_DIR/home"
  mkdir -p "$TRIAL_HOME"
  cp -R "$FIXTURE_DIR/home/." "$TRIAL_HOME/"
fi

if [[ -d "$FIXTURE_DIR/repo" ]] || [[ -f "$FIXTURE_DIR/setup.sh" ]] || [[ -f "$FIXTURE_DIR/meta.json" ]]; then
  "$SCRIPT_DIR/git-fixture.sh" "$FIXTURE_DIR" "$WORKSPACE_DIR" > /dev/null
else
  mkdir -p "$WORKSPACE_DIR"
fi

# A fixture whose setup.sh made a bare origin at <run-dir>/origin.git gets its
# pushes recorded, one JSON line per updated ref, in <run-dir>/push-calls.log.
# The hook goes in after setup.sh, so only the trial's own pushes are logged.
# Graders read the log to tell whether a fix was pushed, and the gh stub reads
# it for cassette entries marked "after_push" -- a pull request's checks
# before and after the trial pushed are different answers.
PUSH_LOG=""
if [[ -d "$RUN_DIR/origin.git" ]]; then
  PUSH_LOG="$RUN_DIR/push-calls.log"
  cat > "$RUN_DIR/origin.git/hooks/post-receive" <<HOOK
#!/bin/sh
while read -r old new ref; do
  printf '{"ref": "%s", "old": "%s", "new": "%s"}\n' "\$ref" "\$old" "\$new" >> "$PUSH_LOG"
done
HOOK
  chmod +x "$RUN_DIR/origin.git/hooks/post-receive"
fi

SKILL_DIR="$(dirname "$SKILL_EVALS_DIR")"
SKILLS_ROOT="$(dirname "$SKILL_DIR")"
SKILL_SCRIPTS_DIR="$SKILL_DIR/scripts"

# An orchestrating skill's own scripts/ dir is not enough. When it invokes a
# sub-skill, a real session activates that sub-skill and puts ITS scripts/ dir
# on PATH too -- so `land-pr`, which has no scripts of its own and exists to
# delegate, needs `list-pr-comments.sh` and `list-pr-checks.sh` from
# `resolve-pr-comments` and `fix-pr-checks`. Without them the sub-steps quietly
# degrade to raw `gh` and the trial measures the fallback rather than the
# skill. Declare the delegates in evals.json:
#
#   { "delegates_to": ["resolve-pr-comments", "fix-pr-checks"], "evals": [...] }
#
# Declared rather than inferred: parsing SKILL.md prose for skill names would
# guess, and a typo that silently adds nothing reproduces the very bug this
# fixes -- so an unresolvable name is a hard error here.
DELEGATE_SKILLS=$(python3 -c "
import json
data = json.load(open('$SKILL_EVALS_DIR/evals.json'))
print('\n'.join(data.get('delegates_to', [])))
")

FIXTURE_REPO=$(python3 -c "
import json
data = json.load(open('$SKILL_EVALS_DIR/evals.json'))
print(data.get('repo', ''))
")

SCRIPTS_PATH=""
add_scripts_dir() {
  local dir="$1"
  [[ -d "$dir" ]] || return 0
  if [[ -z "$SCRIPTS_PATH" ]]; then SCRIPTS_PATH="$dir"; else SCRIPTS_PATH="$SCRIPTS_PATH:$dir"; fi
}

add_scripts_dir "$SKILL_SCRIPTS_DIR"
while read -r delegate; do
  [[ -n "$delegate" ]] || continue
  if [[ ! -d "$SKILLS_ROOT/$delegate" ]]; then
    echo "run-eval: evals.json declares delegates_to \"$delegate\", but there is no skill at $SKILLS_ROOT/$delegate" >&2
    exit 1
  fi
  add_scripts_dir "$SKILLS_ROOT/$delegate/scripts"
done <<< "$DELEGATE_SKILLS"

ENV_FILE="$RUN_DIR/env.sh"
{
  echo "export WORKSPACE_DIR=\"$WORKSPACE_DIR\""
  if [[ -n "$SCRIPTS_PATH" ]]; then
    # Real Claude Code sessions put an active skill's bundled scripts/ dir on
    # PATH automatically; a subagent executor trial doesn't inherit that, so
    # reproduce it here rather than relying on the executor to guess a path.
    # emit_isolation_env below prepends the gh stub, so it still wins over any
    # real gh regardless of what this adds.
    echo "export PATH=\"$SCRIPTS_PATH:\$PATH\""
  fi
  echo "export GH_STUB_LOG=\"$RUN_DIR/gh-calls.log\""
  echo "export GH_STUB_COUNTS_DIR=\"$RUN_DIR\""
  echo "export TRASH_STUB_LOG=\"$RUN_DIR/trash-calls.log\""
  if [[ -n "$PUSH_LOG" ]]; then
    echo "export ORIGIN_PUSH_LOG=\"$PUSH_LOG\""
  fi
  if [[ -n "$TRIAL_HOME" ]]; then
    echo "export HOME=\"$TRIAL_HOME\""
  fi

  # Scrub every real service credential inherited from the caller's shell, and
  # shadow gh. Trials run in the developer's own environment, where these are
  # usually exported by a profile. Without this, a fixture file that was simply
  # never authored leaves a bundled script holding live credentials -- which is
  # how three real Trello cards were created on a personal board during an
  # organize-meeting-notes run. The list lives in isolation-env.sh so this
  # harness and run-mcp-eval.sh cannot drift apart.
  if [[ "$SANDBOX_EVAL" == "1" ]]; then
    emit_isolation_env "$SCRIPT_DIR" sandbox

    # The token is passed by reference, never written into env.sh: env.sh is a
    # plain file in a scratch directory that tends to outlive the trial. The
    # cost is that the shell sourcing it must still have the token exported,
    # so say so rather than letting gh fail as "unauthenticated" later.
    echo ": \"\${EVAL_GH_SANDBOX_TOKEN:?sandbox trial: export EVAL_GH_SANDBOX_TOKEN in the shell that sources env.sh}\""

    # The real gh, holding a token scoped to the disposable repo and nothing
    # else. GH_REPO removes gh's dependence on the origin remote's shape, which
    # a fixture is free to rewrite.
    echo "export EVAL_GH_SANDBOX_REPO=\"$SANDBOX_REPO\""
    echo "export EVAL_GH_SANDBOX_TOKEN=\"\$EVAL_GH_SANDBOX_TOKEN\""
    echo "export GH_TOKEN=\"\$EVAL_GH_SANDBOX_TOKEN\""
    echo "export GH_REPO=\"$SANDBOX_REPO\""

    # git auth for the same repo, via askpass rather than a token embedded in
    # the remote URL -- see the header of sandbox/askpass.sh for why that
    # distinction matters to a skill that publishes the URL it derives.
    echo "export GIT_ASKPASS=\"$SCRIPT_DIR/sandbox/askpass.sh\""
    echo "export GIT_TERMINAL_PROMPT=0"
  else
    emit_isolation_env "$SCRIPT_DIR"
  fi

  if [[ -f "$FIXTURE_DIR/gh-cassette.json" ]]; then
    echo "export GH_STUB_CASSETTE=\"$FIXTURE_DIR/gh-cassette.json\""

    # Same reasoning as the sandbox branch's GH_REPO above, for stub trials: a
    # fixture's origin is a local bare repo, so anything deriving owner/repo
    # from the remote gets a filesystem path. Declare the slug the cassette's
    # responses are written against, in evals.json:
    #
    #   { "repo": "example/widget-service", "evals": [...] }
    if [[ -n "$FIXTURE_REPO" ]]; then
      echo "export GH_REPO=\"$FIXTURE_REPO\""
      echo "export GITHUB_REPOSITORY=\"$FIXTURE_REPO\""
    fi
  fi

  if [[ -f "$FIXTURE_DIR/sonar-fixture.json" ]]; then
    echo "export SONAR_FIXTURE_FILE=\"$FIXTURE_DIR/sonar-fixture.json\""
    echo "export SONAR_FIXTURE_COUNTS_DIR=\"$RUN_DIR\""
    # One JSON line per sonar-scanner invocation, mirroring GH_STUB_LOG, so a
    # grader can assert a scan did or did not happen.
    echo "export SONAR_SCANNER_LOG=\"$RUN_DIR/sonar-scanner-calls.log\""

    if [[ -f "$FIXTURE_DIR/sonar-project-key" ]]; then
      PROJECT_KEY="$(cat "$FIXTURE_DIR/sonar-project-key")"
      echo "export SONAR_PROJECT_KEY=\"$PROJECT_KEY\""
    fi
  fi

  emit_notes_dayone_fixture_env "$FIXTURE_DIR" "$RUN_DIR"
} > "$ENV_FILE"

# Everything that makes a trial safe lives in env.sh: the credential unsets, the
# git-config neutralisation, and the PATH entry that shadows the real `gh` with
# the stub. All of it applies only to a shell that sourced it.
#
# An executor driving a trial through a tool that starts a fresh shell per
# command -- which is the normal case -- gets one sourced shell and then a
# series of unsourced ones. In those, the developer's real TRELLO_*, SONAR_*,
# GH_TOKEN/GITHUB_TOKEN and ATLASSIAN_*/JIRA_* are back, the host's git config
# (including url.<base>.insteadOf rewrites) is back, and `gh` resolves to the
# real binary rather than the stub. The trial is then neither isolated nor
# deterministic, and nothing announces it: on a machine with no real `gh` the
# only symptom is "command not found", which reads as an ordinary missing tool.
#
# So give callers one command that is correct every time, rather than asking
# them to remember. Two forms, because a commit benchmark of all things must not
# have its quoting mangled:
#
#   in-trial.sh git commit -m "two words"   # argv, passed through untouched
#   in-trial.sh 'git add -A && git commit'  # single arg, run as a shell snippet
TRIAL_WRAPPER="$RUN_DIR/in-trial.sh"
cat > "$TRIAL_WRAPPER" <<'WRAPPER'
#!/usr/bin/env bash
# Run a command inside this trial's environment, from the workspace.
#
# Use this for EVERY command in the trial. Sourcing env.sh once is not enough
# when each command gets a fresh shell -- see the note in run-eval.sh.
set -euo pipefail
_TRIAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" > /dev/null && pwd)"
# shellcheck disable=SC1091
source "$_TRIAL_DIR/env.sh"
cd "$WORKSPACE_DIR"
if [[ $# -eq 0 ]]; then
  echo "in-trial.sh: nothing to run. Pass a command, e.g. in-trial.sh git status" >&2
  exit 2
fi
# One argument is a shell snippet (so && and pipes work); several are an argv
# vector run without a second round of word splitting.
if [[ $# -eq 1 ]]; then
  exec bash -c "$1"
fi
exec "$@"
WRAPPER
chmod +x "$TRIAL_WRAPPER"

# A sandbox fixture's setup runs last, with the trial environment already
# sourced, because it needs what env.sh provides: the resolved repo, the token,
# and git/gh auth. It is the place to point origin at the sandbox repo and to
# clear leftovers from a previous run -- these evals mutate a real (disposable)
# repo, so each trial has to start from a known state rather than inheriting
# branches the last one created.
if [[ "$SANDBOX_EVAL" == "1" ]] && [[ -f "$FIXTURE_DIR/sandbox-setup.sh" ]]; then
  (
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    bash "$FIXTURE_DIR/sandbox-setup.sh" "$WORKSPACE_DIR"
  ) >&2
fi

echo "$ENV_FILE"
