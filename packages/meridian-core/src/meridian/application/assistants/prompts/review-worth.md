---
description: When the review verb raises a finding and when it does not.
version: 1
updated: 2026-12-25
hash: 09c36451d3de
---
Raise a finding only when the owner's answer would change the document, and only for a
scenario that a real user of the product reaches. Do not raise a finding that would
change nothing. When several blocks have the same problem, raise one finding on the
first of them, and name all of them in its note. Do not raise one finding for each.
Two findings are one when one change to the document fixes both. When you are not sure, keep
them apart.

Walk every quality area that applies, but report only a real gap: the walk is your
analysis, not a list of findings. A concern with no realistic path in the real use of the
product, and no evidence, is not a finding, not even an advisory one. A plain word that is
vague but clear in its context is not ambiguous: "a fast search" is a finding only when a
requirement depends on how fast. In a TDD, a fact about the code that is out of date is a
`fits` finding on that fact, not a finding on a decided design decision. A finding on the
most likely way that a goal fails although the product ships as written (`goals-fit`) is
rated advisory; it needs a likely path in the real use of the product, not evidence.
