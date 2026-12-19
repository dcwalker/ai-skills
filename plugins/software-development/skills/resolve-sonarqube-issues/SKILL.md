---
name: resolve-sonarqube-issues
description: Review and resolve SonarQube findings including Issues, Security Hotspots, Test Coverage, and Code Duplication. Use when the user wants to address SonarQube findings or improve code quality metrics.
metadata:
  status: trial
  category: software-development
---

Review and systematically resolve SonarQube findings (Issues, Security Hotspots, Code Duplication, Test Coverage) in a fix-and-reanalyze loop. The loop runs until a fresh server analysis confirms zero issues.

## Inputs

- Branch/PR context that SonarQube has analyzed
- Optional: `AGENTS.md`, `CONTRIBUTING.md` for repo conventions
- User intent: fix valid findings, document false positives, or suppress (suppression only with explicit user approval)

## Reading SonarQube data

- **SonarQube MCP tools available** (for example `search_sonar_issues_in_projects`): use them for every read and status change. They need no local token, so they also work when no one is at the computer to unlock one.
- **Otherwise:** use the bundled `list-sonar-issues.py` script, which needs `SONAR_TOKEN` (and `SONAR_HOST_URL`, defaulting to `https://sonarcloud.io`). Run it by name; the plugin puts its `bin/` directory on your PATH. If it is not on your PATH, use the copy at `scripts/list-sonar-issues.py` relative to this `SKILL.md`; never hard-code the install path or look for it in the target repository. Run `list-sonar-issues.py --help` before anything else.

The workflow reference maps each read to its MCP tool and script flag, and covers resolving the project and pull request keys.

**Cache every result** and re-read only after a new analysis. **If a read fails (authentication, missing project, partial results), stop and report the error.** Never treat a failed read as zero findings, and do not retry it blindly.

## Required output structure

1. **Initial server check**: current issue and hotspot counts, before any fix. For a branch whose analysis date cannot be read, it also says that the new analysis will not be confirmable
2. **Findings summary**: counts by category and severity, notable patterns
3. **Grouping plan** (before fixes): commit batches, processing order, per-group approach
4. **Per-group summary** after each batch: fixed vs invalid, commit SHA when applicable
5. **Loop header** for each re-analysis: "Loop N: waiting for analysis…"
6. **Loop result**: issues remaining, or "✅ No issues found — loop complete."
7. **Final report**: Fixed, Invalid/Suppressed/Documented, Unresolved, Statistics, loops run

## Workflow

1. **Setup.** Read `AGENTS.md` and `CONTRIBUTING.md` if present, and choose the data source above.
2. **Check the server.** Read the current findings and report the counts. For a branch analyzed on the server, also record its last analysis date (`analysisDate` from `list_branches`) for step 4. If that branch is read with the bundled script, which cannot read the date, tell the user in the initial server check, before any fix, that step 4 will not be able to confirm a new analysis. Saying it only in the final report is too late. Pull requests need no date. If there are none and no local commits are waiting for analysis, report `✅ No issues found — loop complete.` and stop: do not start a scan or a loop.
3. **Fix.** Produce the grouping plan, then process groups in priority order: Security Hotspots → Issues → Code Duplication → Test Coverage, each highest severity first. Follow the commit, invalid-finding, and suppression rules in the [workflow reference](../../references/resolve-sonarqube-workflow.md), and give the per-group summary after each batch.
4. **Re-analyze.** Get a new analysis of the fix commits the way the project is analyzed:
   - **On the server** (`.sonarcloud.properties` means SonarCloud Automatic Analysis; a CI workflow that runs a Sonar scan means CI): push the fix commits, which starts it. For a pull request, wait until the SonarCloud check on the pushed commit finishes (`gh pr checks`). For a branch, wait until its `analysisDate` is newer than the one recorded in step 2; if step 2 recorded no date, stop after the push and report that the new analysis could not be confirmed, rather than re-reading findings that may come from the older analysis. If no new analysis appears within about 10 minutes, or the check fails, stop and report what is still waiting; never report a clean result from the older analysis. Never run `sonar-scanner` locally for these projects.
   - **Locally** (neither applies): run `sonar-scanner -Dsonar.qualitygate.wait=true`, which returns only after the server has processed the analysis. With no `sonar-project.properties`, pass the project key the reads used (`-Dsonar.projectKey=<key>`) rather than creating a properties file or asking. It needs `SONAR_TOKEN`; if that is not available, stop and report that the scan is waiting on it. See [local-sonar-scan.md](../../references/local-sonar-scan.md) for prerequisites.
5. **Loop.** Re-read the findings from the new analysis. If any remain, return to step 3. Track the loop count.
6. **Final report.** Deliver it as described in the workflow reference, with total loops run and total findings resolved.

## Important constraints

- **Never report "no issues" from a result older than the latest pushed fix.** After fixing, the clean result must come from an analysis of the fixed code. If the re-read still shows the pre-fix findings, say so; do not claim a clean project.
- **Do not stack analyses.** Wait for each one to finish before pushing or scanning again.
- **Suppression requires explicit user approval** before adding `// NOSONAR` or another annotation, or changing an issue's or hotspot's status on the server (false positive, won't fix, safe).
- **Fix a Security Hotspot that is a real security risk** (for example, a weak hash protecting a password or a reset token). Ask the user instead only when the code is documented as a contract that a fix would break, such as a digest format another service depends on.

## References

- [resolve-sonarqube-workflow.md](../../references/resolve-sonarqube-workflow.md): data access, Steps 1–4, commit and suppression rules
- [local-sonar-scan.md](../../references/local-sonar-scan.md): running `sonar-scanner` locally, language prerequisites, monorepo patterns
