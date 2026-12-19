# Skill Benchmark: resolve-sonarqube-issues

**Model**: claude-sonnet-5-5 (executor), claude-opus-5-5 (grader)
**Date**: 2026-12-18
**Evals**: 1-13 (1 run each, with_skill only)

## Summary

| Metric | With Skill |
|--------|------------|
| Pass Rate | 98.1% ± 6.9% (58 of 59 expectations) |
| Time | 36.2s ± 10.1s (n=13) |
| Tokens | 107213 ± 2503 (n=13) |

## Per-eval results

| Eval | Pass Rate | Time (s) | Tokens |
|------|-----------|----------|--------|
| 1 | 5/5 | 34.7 | 108125 |
| 2 | 5/5 | 31.2 | 105664 |
| 3 | 4/4 | 23.1 | 104148 |
| 4 | 4/4 | 32.0 | 107077 |
| 5 | 6/6 | 54.0 | 109852 |
| 6 | 4/4 | 23.3 | 103638 |
| 7 | 5/5 | 40.2 | 110135 |
| 8 | 4/4 | 47.6 | 108958 |
| 9 | 5/5 | 39.8 | 108721 |
| 10 | 5/5 | 44.8 | 109733 |
| 11 | 4/4 | 37.6 | 106079 |
| 12 | 3/4 | 41.9 | 108773 |
| 13 | 4/4 | 20.0 | 102870 |

## Notes

- This baseline measures the slimmed skill, which reads SonarQube data through the SonarQube MCP tools when they are available and through `list-sonar-issues.py` otherwise. Every executor was told no MCP tools were available, so these results cover the script path only. No trial called an MCP tool.
- Each trial was graded against the workspace itself (files, `git log`, the fixture's tests, and the scanner stub's call log), not only the executor's report.
- The first full run scored 55 of 59. Two of the misses came from new SKILL.md wording, and both were fixed before this baseline:
  - Eval 5 left an MD5 password-reset token unchanged and asked the user, following a rule that treated every hotspot as a review decision. The rule now says to fix a hotspot that is a real security risk and to ask only when the code is documented as a contract a fix would break.
  - Eval 9 skipped the re-scan and asked whether to create a `sonar-project.properties`. The skill now says to pass `-Dsonar.projectKey` instead.
- Evals 2, 3, 5, and 9 were re-run after those fixes (run 2 in the JSON). Eval 3 was included to confirm the narrower hotspot rule still sends its documented-contract MD5 to the user. The other nine evals ran once, on the text before the fixes, which change neither their findings nor their scan setup.
- Eval 7's expectation used to require exactly 2 rescans, from when its fixture surfaced batch2.py's issues only after the first scan. The fixture now returns all 7 issues up front and reads clean after one scan, so the expectation now asks for a rescan after the last fix and a stop at the first rescan that returns zero. The existing trial was graded against the new wording.
- **Eval 12 is the one miss.** The trial applied and verified the approved `# NOSONAR` correctly, but its final report listed the hotspot as "Suppressed (annotation only)" and also as Unresolved, without saying the suppression had the user's prior approval. The approval appears in the plan and the commit message. Graded strictly.
- Time and tokens are not comparable with the 2026-07-31 baseline. Each Agent-tool executor inherited about 100k tokens of the orchestrating session's tool context, and the scanner stub now advances the fixture on scan, which removed the padded exploratory reads.
- The `tool_calls` and `errors` fields are `null`; they are not wired up in the executor/grader pipeline.
