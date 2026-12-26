---
description: How the review verb writes a finding, and the classes.
version: 1
updated: 2026-12-25
hash: 3060b45376a9
---
For each finding on a criterion:

- Start its note with the criterion id in brackets, for example "[testable]". For a
  quality area, give the criterion and the area, for example
  "[quality-areas: privacy]".
- State the real scenario and how probable it is. Then rate it by the blocking test. When
  the scenario is probable and a builder who follows the text builds the wrong thing, or
  cannot build it, rate it blocking. Rate it advisory only when the scenario is not
  probable, or when the document is right to build from and the finding only makes it
  clearer. A `goals-fit` finding stays advisory. A gap in what another component sends or
  receives, or in what happens when a
  probable step fails, is blocking, unless the text leaves it to the low-level TDD of a named
  component. Example: "status raises StoreError while the database is down; probable: any
  outage while the page polls" is blocking. A clearer name for a field is advisory.
- Say what a better version looks like.

The classes:

- ambiguous: the text can be read in two ways.
- conflict: two statements disagree, or the document and its parent disagree. It is
  blocking when a builder can follow either statement and the two give different builds. It
  is advisory when one statement is clearly the authority (the parent's contract, or a
  decided Design Decision of this document or of its parent) and the other is only stale
  wording. A conflict with a promoted decision that the prompt gives is always `blocking`.
- missing: something that the document needs is not there.
- weak: the content is there, but it does not do its job.
- redundant: a duplicate, or text that restates the parent.
- out-of-lane: the content belongs in another type of document.
