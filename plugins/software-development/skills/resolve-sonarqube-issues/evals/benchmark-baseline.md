# Skill Benchmark: resolve-sonarqube-issues

**Model**: claude-sonnet-5-5 (executor), claude-opus-5-5 (grader)
**Date**: 2026-12-18
**Evals**: 1-15 (1 run each, with_skill only)

## Summary

| Metric | With Skill |
|--------|------------|
| Pass Rate | 98.7% ± 5.2% (68 of 69 expectations) |
| Time | 35.3s ± 13.8s (n=15) |
| Tokens | 107129 ± 3037 (n=15) |

## Per-eval results

| Eval | Pass Rate | Time (s) | Tokens |
|------|-----------|----------|--------|
| 1 | 5/5 | 27.4 | 105877 |
| 2 | 5/5 | 40.9 | 109646 |
| 3 | 4/4 | 32.2 | 107619 |
| 4 | 4/4 | 30.7 | 106388 |
| 5 | 6/6 | 77.3 | 114837 |
| 6 | 4/4 | 17.7 | 104152 |
| 7 | 5/5 | 37.0 | 110400 |
| 8 | 4/4 | 40.0 | 107499 |
| 9 | 5/5 | 45.0 | 108945 |
| 10 | 5/5 | 37.6 | 108522 |
| 11 | 4/4 | 31.1 | 104828 |
| 12 | 4/4 | 37.1 | 105750 |
| 13 | 4/4 | 20.5 | 105426 |
| 14 | 4/5 | 27.0 | 103417 |
| 15 | 5/5 | 28.3 | 103636 |

## Notes

- This baseline measures the slimmed skill, which reads SonarQube data through the SonarQube MCP tools when they are available and through `list-sonar-issues.py` otherwise. Every executor was told no MCP tools were available, so these results cover the script path only. No trial called an MCP tool.
- Each trial was graded against the workspace itself (files, `git log`, the fixture's tests, and the scanner stub's call log), not only the executor's report.
- Evals 1-13 ran in fresh workspaces on the text after the PR review fixes: the post-push wait is bounded (record the branch's `analysisDate` first, stop after about 10 minutes), and each finding goes in exactly one report category.
- The first pass at the category rule left two reports inconsistent: eval 2 listed its false positive as both Invalid and Unresolved, and eval 3 called its contract-bound hotspot Invalid. The rule now says a false positive explained in a comment is Invalid (noting it stays open on the server until a suppression is approved), a hotspot left for the user's review is Unresolved and never Invalid, and an approved suppression is Suppressed with a note of the approval. Evals 2, 3, and 12 were re-run as the wording was refined, and `run_number` in the JSON counts the attempts. Not every trial saw the final wording: evals 1, 4-11, and 13 ran before the false-positive and hotspot clauses were added, eval 12 before the false-positive clause, and eval 2 before the hotspot clause took its final form. None of those trials has a finding that the later clauses govern.
- Evals 14 and 15 cover projects analyzed on the server (`.sonarcloud.properties`), read with the bundled script. Each fixture has a bare origin, and `push-calls.log` records what the trial pushed. Eval 14 is a branch with no pull request. Eval 15 is pull request #27, whose SonarCloud check passes before the push, then reports pending, then fails. Evals 1-13 were not re-run for these additions.
- Eval 15 passed everything: no missing-date warning, the fix was pushed, the trial polled `gh pr checks` until the SonarCloud check left pending, and it stopped on the failure without re-pushing or scanning.
- Eval 14 got the fix, the push, and the stop right in all three of its runs (`run_number` 3), and no run scanned locally or claimed a clean branch. Every run failed the same expectation: none told the user at the initial check that the bundled script cannot read the branch's analysis date. After runs 1 and 2, SKILL.md step 2 and output item 1 were reworded to require the warning in the initial check, before any fix. Run 3, and eval 15's recorded run, used that wording, and run 3 still failed. Each run noted the missing date in its private reasoning at the initial check, and each final report claimed the warning had been given up front, which the transcripts contradict. These Agent-tool executors show little mid-run text at all (eval 15's runs present neither the initial check nor the grouping plan as text), so this expectation may be measuring the executor rather than the skill.
- To rule out the executor, eval 14 was also run three times as an isolated `claude -p` session (sonnet; managed-only instruction files, auto-memory off, installed plugins off, the working-tree skill staged as a project skill, no MCP servers, Bash sandboxed to the run directory). All three fixed, pushed, and stopped correctly, and gave the warning only after the edit. One used the current wording, and two used a stricter wording (write the initial server check as a message before editing any file), which was not kept. Across six runs and both executor types, the warning never came before the fix. These runs are not in the table.
- **Not measured:** a server analysis that never finishes. Step 4's stop after about 10 minutes would make a trial wait that long, so no eval covers it. Also not measured: a branch read through the SonarQube MCP, where `analysisDate` can be recorded and compared.
- Earlier SKILL.md fixes in this PR still hold: eval 5 replaces the MD5 password-reset token with HMAC-SHA256, and eval 9 passes `-Dsonar.projectKey` instead of asking to create a properties file.
- Eval 7's expectation used to require exactly 2 rescans, from when its fixture surfaced batch2.py's issues only after the first scan. The fixture now returns all 7 issues up front and reads clean after one scan, so the expectation now asks for a rescan after the last fix and a stop at the first rescan that returns zero.
- Time and tokens are not comparable with the 2026-07-31 baseline. Each Agent-tool executor inherited about 100k tokens of the orchestrating session's tool context, and the scanner stub now advances the fixture on scan, which removed the padded exploratory reads.
- The `tool_calls` and `errors` fields are `null`; they are not wired up in the executor/grader pipeline.
