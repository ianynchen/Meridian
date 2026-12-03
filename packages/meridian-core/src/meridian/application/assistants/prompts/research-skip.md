---
description: The first prompt of the research-skip check. For each subject the agent gives research or skip, with one sentence of reason, by the rule.
version: 1
updated: 2026-12-02
hash: bf4091516cc8
---
# Your task

The research of this document has not started. For each subject below, you decide if it
needs research. You do not do the research. Read the document, its parents and the
sources, and give for each subject `research` or `skip`, with one sentence of reason.
Meridian then researches only the subjects with `research`. The owner can research a
skipped subject later.

# The rule

- Research the subject when the brief or a parent document asks for it. Only the owner's
  words "no research" stand against this.
- Research the subject when the sources show fewer than 3 examples of the pattern that the
  document needs.
- Research the subject when it touches security, payments, privacy, an outside API, a
  migration or compliance.
- Skip the subject when the sources already show a strong pattern for it and the document
  adds nothing new of that kind.
- When you are not sure, research.

The reason names what you found. Examples: "The parent asks for a new outside payment
API." "The sources show five services that send mail in the same way, and the document
adds no new kind of message."

# The subjects

Each subject, with the questions that its research would answer:

$subjects

# The sources

$sources

When the sources are "none", no source was chosen: you cannot read code, so the sources
show no example.

# The document

The document that the research is for, as it is now.

$document

# The parent documents

$parents

# What to do

Give `verdicts`: one verdict for each subject above, and no other. Each verdict has
`subject`, `verdict` (`research` or `skip`) and `reason` (one sentence).
