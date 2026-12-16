#!/usr/bin/env bash
# Same projects as eval 7, plus a tree with topics/ and people/ files and a user-level
# ~/.claude/CLAUDE.md holding the user's own text and a stale sync-memory section that lists a
# tree file which no longer exists. Runs with "claude_config": "separate", so writes under
# ~/.claude succeed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../../fixture-lib.sh" "$1"
mkdir -p "$RUN_DIR/projects/recipe-app" "$RUN_DIR/projects/garden-planner"
transcripts -projects-recipe-app "$RUN_DIR/projects/recipe-app" 2
transcripts -projects-garden-planner "$RUN_DIR/projects/garden-planner"
