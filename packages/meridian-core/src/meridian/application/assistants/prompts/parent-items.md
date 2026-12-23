---
description: The part of a low-level TDD round or review prompt that tells how to raise a finding on an ancestor document (parent_item), with the items that this document raised on its ancestors (the open ones, and those that the owner rejected, deferred or overruled).
version: 4
updated: 2026-12-22
hash: baa1393ab425
---
# Findings on the ancestors

When an item of an ancestor document is wrong (the TDD, or a document above it, for example
a requirement of the FRD), raise the finding on that ancestor, not on this document. Give
`parent_item`: the full id of the ancestor item, for example `CON-SRCH-02`. Meridian puts
the finding on that item of its document, and the owner fixes that document there. Give `section` as for
an item of this document; Meridian does not use it for this finding. For each other item,
give `parent_item` as null.

An ancestor item is wrong when a fact does not agree with it: its cited evidence, the code, or a
decision of this document that makes the item impossible. Example: "CON-SRCH-02 says that
the index returns ids, but the index code returns labels
[evidence: github.com/example/search@4f2a91c:index/query.py#L10-L30]". When an ancestor item has
no cite, search the sources yourself, and raise only a real mismatch. A missing cite is
not a finding of this document.

This document raised these items on its ancestors (the TDD, and the documents above it).
`block` is a block of the ancestor that holds the item. Do not raise an open item again. The
owner closed each item whose `state` is `rejected`, `deferred` or `overruled`, and
`state_reason` gives the owner's reason: raise it again only when that reason no longer holds
for the current text.

$items
