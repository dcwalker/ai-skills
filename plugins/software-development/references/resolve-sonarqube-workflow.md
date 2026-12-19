# Resolve SonarQube: detailed workflow

Supporting detail for [resolve-sonarqube-issues](../skills/resolve-sonarqube-issues/SKILL.md). Use this for data access, grouping rules, fix batches, commit/comment conventions, and the final report shape.

## Data access

### SonarQube MCP tools

Resolve the keys first:

- **Project key:** `sonar.projectKey` from `sonar-project.properties` or `.sonarcloud.properties`; if neither sets it, find the project with `search_my_sonarqube_projects` (call `list_organizations` first when the organization is not known).
- **Pull request key:** match the current branch in `list_pull_requests`, and pass that key as `pullRequest`. Never pass a git branch name as `pullRequest`, and never pass both `branch` and `pullRequest`. With no pull request, pass `branch`.

| Need | Tools |
|------|-------|
| Issues | `search_sonar_issues_in_projects` |
| Security Hotspots | `search_security_hotspots`, then `show_security_hotspot` for detail |
| Rule guidance | `show_rule` |
| Code Duplication | `search_duplicated_files`, then `get_duplications` per file |
| Test Coverage | `search_files_by_coverage`, then `get_file_coverage_details` per file |
| Quality gate and new-code metrics | `get_project_quality_gate_status`, `get_component_measures` |
| Branch analysis date | `list_branches` (`analysisDate`); the script has no equivalent |
| Status changes (approval required) | `change_sonar_issue_status`, `change_security_hotspot_status` |

### Script: `list-sonar-issues.py`

- Run with `--help` first to learn flags and output shape.
- Run with `--summary` for counts, and with **no flags** to list Issues, Security Hotspots, Test Coverage, and Code Duplication for the current PR (or context the script resolves).
- A run can take a minute or more.

## Step 1: Report findings breakdown

Before making any fixes, present a findings summary:

- Total count of findings by category (Issues, Security Hotspots, Code Duplication, Test Coverage)
- Breakdown by severity within each category
- Note any patterns (e.g., "12 issues are the same lint rule in different files")

## Step 2: Create a grouping plan

Review all findings holistically and present a grouping plan:

- Which findings will be grouped into a single commit (same rule, same severity/type)
- The processing order, prioritized as:
  1. Security Hotspots (highest severity first)
  2. Issues (highest severity first)
  3. Code Duplication
  4. Test Coverage
- For each group: how many items, the planned fix approach, and whether any appear invalid

Present this plan before starting fixes.

## Step 3: Fix or comment on each group

Work through each group following this workflow:

1. Review the issue(s) and confirm whether they are valid.

2. If the issue(s) are valid:
   - Fix the issue(s) in the code.
   - Group similar issues into a single commit when appropriate.
   - The commit message should include:
     - A clear description of what was fixed.
     - The SonarQube issue type, message, and severity.
     - The SonarQube issue URL(s).

3. If an issue is not valid:
   - Add a code comment explaining why it is not valid.
   - Include the SonarQube issue type, severity, and URL in the comment.
   - Do not suppress the issue without approval.
   - Suppressing SonarQube items requires user approval. Propose why suppression is appropriate and wait for confirmation before proceeding.
   - When suppression IS approved (in the invoking request or a later
     confirmation), apply the actual suppression mechanism (`# NOSONAR`, a
     suppression annotation, or marking the hotspot reviewed/safe via the
     API), not just an explanatory comment. Before categorizing the item as
     Suppressed in the final report, verify the suppression exists: re-read
     the file and confirm the annotation is present (or confirm the API
     status change). If you deliberately chose documentation-only instead,
     categorize the item as Documented, never Suppressed. The report must
     describe what was actually done, not what was authorized.

After processing each group, output a brief summary of what was done (issues fixed, issues marked invalid, commit SHA if applicable) before moving to the next group.

## Step 4: Final report

After fixing all valid issues, provide a structured summary:

1. **Fixed**: Count and list of issues fixed, with commit SHAs
2. **Invalid/Suppressed/Documented**: Count and list, with reasons, using these categories precisely. *Invalid* means the finding is a false positive: the rule does not actually apply here, and the code comment explains why the finding is wrong. *Suppressed* means a suppression annotation or API status change was applied and verified present. *Documented* means the finding is valid but was deliberately handled with an explanatory comment only, with the comment explaining why no fix or suppression was applied. Put each finding in exactly one category of the report. A Security Hotspot left for the user to review goes under Unresolved, even if it also got a code comment; it is never *Invalid*, because only the review can close it. A false positive explained in a code comment goes under *Invalid*, with a note if it stays open on the server until a suppression is approved; do not also list it as Unresolved. A suppression the user approved in advance goes under *Suppressed*, with a note that it was approved in the request; do not also list it as Unresolved because its server status has not changed yet.
3. **Unresolved**: Any issues that could not be addressed, with the reason
4. **Statistics**: Total findings, total fixed, total invalid, total unresolved

### Verification caveat

Re-reading findings for the same PR does **not** reflect fixes until a new analysis of the pushed commits has finished. Wait for that analysis (SKILL.md step 4) before re-reading, and if the re-read still shows pre-fix findings, report that rather than a clean result.
