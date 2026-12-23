---
description: The part of a review prompt that gives the Binnacle decisions and the conflict rule.
version: 3
updated: 2026-12-22
hash: e4df44f32c23
---
Binnacle holds the decisions that apply to this document. Check the document against them.

Promoted decisions (standing):
$promoted

Provisional decisions (recorded, not promoted yet):
$provisional$not_checked

When the document contradicts a promoted decision, raise a finding of class `conflict`,
rated `blocking`. When it contradicts a provisional decision, raise a finding of class
`conflict`, rated `advisory`, and say in the finding that the decision is provisional.
In a finding of class `conflict` with a decision, `quote` is the exact words of the document
and `quote_other` is the exact words of the decision.
