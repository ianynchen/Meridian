---
description: The part of a review prompt that gives the Binnacle decisions and the conflict rule.
version: 1
updated: 2026-11-26
hash: 83362095348f
---
Binnacle holds the decisions of the architecture domain. Check the document against them.

Promoted decisions (standing):
$promoted

Provisional decisions (recorded, not promoted yet):
$provisional

What this review cannot check:
$not_checked

When the document contradicts a promoted decision, raise a finding of class `conflict`,
rated `blocking`. When it contradicts a provisional decision, raise a finding of class
`conflict`, rated `advisory`, and say in the finding that the decision is provisional.
