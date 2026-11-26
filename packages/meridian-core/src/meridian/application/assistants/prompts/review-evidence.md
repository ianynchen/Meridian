---
description: The part of a review prompt that lists the evidence that changed since its commit, and how to answer for each.
version: 1
updated: 2026-11-26
hash: c4924e7f5c7f
---
# The evidence that changed

The code checked each evidence marker of this document against the commit of its source.
A cited place that did not change since its commit is still current: do not read it again
for the `verified` criterion. These cited places changed between their commit and the
commit of this review:

$evidence

For each one, read the cited place at the cited commit (give that `commit` to the read
tools) and at the source's commit. Then add one entry to `evidence_checks`, with the cite
as `evidence`:
- `changed-true`: the statement is still true at the source's commit.
- `finding`: the statement is not true at the source's commit, or it was not true at the
  cited commit. Raise a finding in `new_items` on the statement and put the cite in its
  note, for example: "The evidence changed since the cite:
  github.com/acme/shop@4f2a91c:orders/api.py#L10-L14 says POST, but orders/api.py uses PUT
  at 9e8d7c6."
