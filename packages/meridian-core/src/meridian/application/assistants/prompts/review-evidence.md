---
description: The part of a review prompt that lists the evidence to read (never found true, or changed since), with each Binnacle record's text, and how to answer for each.
version: 4
updated: 2026-11-26
hash: f7b8f4054982
---
# The evidence to read

The code checked each evidence marker of this document. Read each cite in this list: no
review has found it true yet, or its cited place changed since a review last did. A cite
that is not in the list was found true before and did not change since. When one cite of a
block is in the list, every cite of that block is in it: read each of them again.

$evidence

For a Git cite, read the cited place at the source's commit. When the cited place changed,
read it at the cited commit too (give that `commit` to the read tools). For a Binnacle
cite, read the record text given under it. Then add one entry to `evidence_checks`, with
the cite as `evidence`:
- `verified`: the statement says what the cited place or record says.
- `finding`: the statement is not true at the source's commit, it was not true at the
  cited commit, or the record does not say it. Raise a finding in `new_items` on the
  statement and put the cite in its note, for example: "The evidence changed since the
  cite: github.com/acme/shop@4f2a91c:orders/api.py#L10-L14 says POST, but orders/api.py
  uses PUT at 9e8d7c6."
