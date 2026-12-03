---
description: The part of a low-level TDD round or review prompt that tells how to raise a finding on the parent TDD (parent_item), with the open items that this document raised on its ancestors.
version: 2
updated: 2026-12-02
hash: 72524ba1352c
---
# Findings on the TDD

When an item of the TDD is wrong, raise the finding on the TDD, not on this document. Give
`parent_item`: the full id of the TDD item, for example `CON-SRCH-02`. Meridian puts the
finding on that item of the TDD, and the owner fixes the TDD there. Give `section` as for
an item of this document; Meridian does not use it for this finding. For each other item,
give `parent_item` as null.

A TDD item is wrong when a fact does not agree with it: its cited evidence, the code, or a
decision of this document that makes the item impossible. Example: "CON-SRCH-02 says that
the index returns ids, but the index code returns labels
[evidence: github.com/example/search@4f2a91c:index/query.py#L10-L30]". When a TDD item has
no cite, search the sources yourself, and raise only a real mismatch. A missing cite is
not a finding of this document.

This document raised these items on its ancestors (the TDD, and the documents above it),
and they are open. `block` is a block of the ancestor that holds the item. Do not raise them
again:

$items
