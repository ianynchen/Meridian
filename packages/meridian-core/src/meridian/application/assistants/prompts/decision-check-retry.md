---
description: The second turn of a decision check, when code found that the first answer is not complete. It names the decisions and the earlier findings to answer again.
version: 1
updated: 2026-12-23
hash: 88d7653560af
---
Your answer is not complete. Code compared it with the list and with the lines at the head, and
found this:

$missing

Read the code again where you need it, and correct these entries. This is the last turn.

- For each decision named above, give its whole entry in `results` again, with all its differences,
  also those that were correct. Copy each `quote` from the line that `path` and `line` name at the
  head. Do not change a quote from memory: read the line first.
- `not_obeyed` needs at least one difference. When you find no line for it, the result is `obeyed` or
  `not_touched`.
- When the result is `obeyed` or `not_touched`, but an earlier finding of the decision is `holds`, one of
  the two is wrong. Read the code of the finding, then correct the result or the verdict.
- Use an id in `same_as` for one difference only. Give `null` for each other difference.
- For each earlier finding named above, give its `id` and its `verdict` in `earlier`. When you
  now see another verdict for an earlier finding of a decision named above, give it too.

Leave out all other decisions: your first answer stands for them. Give an empty list where nothing
is named.
