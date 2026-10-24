# Issue tracker: GitHub

Issues and specs for this repository live in [GitHub Issues](https://github.com/dahoui-mohammed-amine/morocco-legal-rag/issues). Use `gh-axi` for GitHub operations; consult its current help for exact flags.

## Conventions

- Create, read, list, comment on, label, and close issues through `gh-axi issue`.
- Apply the configured triage labels from `docs/agents/triage-labels.md` when a workflow requires them.
- Keep pull requests out of the triage queue by default; pull requests are not a request surface for this repository.
- For ticket blockers, use GitHub's native issue-dependency relationship when available. The blocker issue's numeric database ID—not its issue number—is the `issue_id` value. Use `gh-axi api` and its current help for the API operation. If native dependencies are unavailable, record `Blocked by: #<issue-number>` in the issue body.
- No parent issue is assumed. Do not invent one; create sub-issues only when an actual parent issue is provided.

## When a skill says to publish

Create one GitHub issue per approved ticket in dependency order, then set its blocker relationships. Do not publish an unapproved proposal or resolve/modify a parent issue unless explicitly requested.
