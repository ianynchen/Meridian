---
description: The part of a review prompt that lists the evidence to read (never verified, or changed since its commit), and how to answer for each.
version: 2
updated: 2026-11-26
hash: fe9a0679b3ef
---
# The evidence to read

The code checked each evidence marker of this document. Read each cite in this list: no
review has verified it yet, or its cited place changed since its commit. A cite that is
not in the list was verified before and did not change.

$evidence

For each cite, read the cited place at the source's commit. When the cited place changed
since the cite, read it at the cited commit too (give that `commit` to the read tools).
Then add one entry to `evidence_checks`, with the cite as `evidence`:
- `verified`: the statement says what the cited place says, at the source's commit.
- `finding`: the statement is not true at the source's commit, or it was not true at the
  cited commit. Raise a finding in `new_items` on the statement and put the cite in its
  note, for example: "The evidence changed since the cite:
  github.com/acme/shop@4f2a91c:orders/api.py#L10-L14 says POST, but orders/api.py uses PUT
  at 9e8d7c6."
