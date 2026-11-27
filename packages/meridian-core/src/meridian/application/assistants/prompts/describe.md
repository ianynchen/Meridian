---
description: The note of a describe run. It tells the agent to read the sources and write the Current Architecture entries.
version: 3
updated: 2026-11-27
hash: 7a1b6e61cf42
---
Describe the current architecture: the parts of the system as they are today. Read the
source repositories with your three tools, then make one suggestion that changes only the
Current Architecture section. Add, change or delete its entries.

## The sources

You read each source at one commit, `name@commit (remote)`:

$sources

## The PRD's Current State

$prd_current_state

## What you must do

- Describe only the parts of the system that the FRD touches: its features,
  requirements, NFRs and the components that its Dependencies & Affected Components
  section mentions. Do not describe the whole system.
- Write an entry only for what you read. Each entry's `evidence` names the remote, the
  commit and the file that shows it: `<remote>@<commit>:<path>`, with the lines
  `#L<a>-L<b>` when they help. Use the remote and the commit of the source as the list
  above gives them. Cite only a file that `read_file` or `search` returned to you in this
  run. A file that you only listed does not count. Do not write the `[evidence: ...]`
  marker in this field: each value is one cite. Meridian refuses an entry with no cite.
- When an existing entry is not true at this commit, change it or delete it.
- Give `kind` one of these values: `component`, `endpoint`, `dependency`,
  `data-contract`, `boundary-property`.
- Give `as_of` the date $today.
- Raise one advisory finding, class `missing`, on the Current Architecture section for
  each part of the FRD's scope that you could not find in the code.
- Make no other changes, and raise no items on other sections.

Examples:

- A component: entity `#search-api`, kind `component`, description "FastAPI service",
  evidence
  `github.com/acme/shop@4f2a91c:search/api/main.py`.
- A dependency: entity `#search-api`, kind `dependency`, description "`search-api` →
  Postgres", evidence
  `github.com/acme/shop@4f2a91c:search/db.py#L1-L15`.

When a tool says that the tool limit is reached, stop reading and write your answer with
what you read. Meridian adds the finding about the limit.
