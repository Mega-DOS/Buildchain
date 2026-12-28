# GitHub Issues

Run `gh repo view --json nameWithOwner` from the checkout and compare the result with the intended target before publishing. Resolve any mismatch first. Use `--repo OWNER/REPO` when working across repositories. Check ambiguous numbers with `gh pr view NUMBER`. Triage requests as issues. Pull requests can deliver agreed work and small corrections.

## Routine operations

- List open work with `gh issue list --state open`. Inspect a candidate with `gh issue view NUMBER --json number,title,body,labels,comments`.
- Create an issue with `gh issue create --title "..." --body-file -`. Include the problem, scope, acceptance criteria and relevant credits in the Markdown on standard input.
- Use `gh issue edit NUMBER --add-label LABEL --remove-label OLD` to replace a [triage label](triage-labels.md). Keep applicable categories.
- Use `gh issue edit PARENT --add-sub-issue CHILD` to group work and `gh issue edit CHILD --add-blocked-by BLOCKER` to record ordering. Check the resulting relationships. A parent can track independent work.
- Check open blockers with `gh api repos/OWNER/REPO/issues/NUMBER --jq .issue_dependencies_summary.blocked_by`. Verify the actual prerequisite result before acting on a closed blocker.
- Post the result, evidence, limitations and contributor credits with `gh issue comment NUMBER --body-file -` before `gh issue close NUMBER`. Record why work was declined or superseded when closing as unplanned.

Prefer native cross-repository relationships. Where unavailable, link both ends using fully qualified issue references, identify the blocker on the dependent issue and keep a task list on the parent.

## For repositories using Wayfinder

Each map has one `wayfinder:map` issue. Use the local `wayfinder:<type>` label for each child. Omit ordinary triage labels. Choose the first open, unassigned child in map order with no open blockers. Claim it with `gh issue edit NUMBER --add-assignee @me`. Post the answer, close the child and add a summary and link under **Decisions so far** on the map.

*Co-authored by Mega-DOS contributors and OpenAI Codex.*
