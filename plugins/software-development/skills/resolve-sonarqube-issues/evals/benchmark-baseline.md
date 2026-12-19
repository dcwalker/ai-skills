# Skill Benchmark: resolve-sonarqube-issues

**Model**: claude-sonnet-5-5 (executor), claude-opus-5-5 (grader)
**Date**: 2026-12-18
**Evals**: 1-13 (1 run each, with_skill only)

## Summary

| Metric | With Skill |
|--------|------------|
| Pass Rate | 100.0% ± 0.0% (59 of 59 expectations) |
| Time | 36.5s ± 14.6s (n=13) |
| Tokens | 107684 ± 2874 (n=13) |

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

## Notes

- This baseline measures the slimmed skill, which reads SonarQube data through the SonarQube MCP tools when they are available and through `list-sonar-issues.py` otherwise. Every executor was told no MCP tools were available, so these results cover the script path only. No trial called an MCP tool.
- Each trial was graded against the workspace itself (files, `git log`, the fixture's tests, and the scanner stub's call log), not only the executor's report.
- All 13 evals ran in fresh workspaces on the text after the PR review fixes: the post-push wait is bounded (record the branch's `analysisDate` first, stop after about 10 minutes), and each finding goes in exactly one report category.
- The first pass at the category rule left two reports inconsistent: eval 2 listed its false positive as both Invalid and Unresolved, and eval 3 called its contract-bound hotspot Invalid. The rule now says a false positive explained in a comment is Invalid (noting it stays open on the server until a suppression is approved), a hotspot left for the user's review is Unresolved and never Invalid, and an approved suppression is Suppressed with a note of the approval. Evals 2, 3, and 12 were re-run as the wording was refined, and `run_number` in the JSON counts the attempts. Not every trial saw the final wording: evals 1, 4-11, and 13 ran before the false-positive and hotspot clauses were added, eval 12 before the false-positive clause, and eval 2 before the hotspot clause took its final form. None of those trials has a finding that the later clauses govern.
- **Not measured:** the later SKILL.md changes for a branch analyzed on the server and read with the bundled script. In that case step 2 warns that no analysis date can be read, and step 4 stops after the push. Every eval fixture scans locally, so no eval reaches that path, and the suite was not re-run for them.
- Earlier SKILL.md fixes in this PR still hold: eval 5 replaces the MD5 password-reset token with HMAC-SHA256, and eval 9 passes `-Dsonar.projectKey` instead of asking to create a properties file.
- Eval 7's expectation used to require exactly 2 rescans, from when its fixture surfaced batch2.py's issues only after the first scan. The fixture now returns all 7 issues up front and reads clean after one scan, so the expectation now asks for a rescan after the last fix and a stop at the first rescan that returns zero.
- Time and tokens are not comparable with the 2026-07-31 baseline. Each Agent-tool executor inherited about 100k tokens of the orchestrating session's tool context, and the scanner stub now advances the fixture on scan, which removed the padded exploratory reads.
- The `tool_calls` and `errors` fields are `null`; they are not wired up in the executor/grader pipeline.
