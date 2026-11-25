---
description: The rule that each Current Architecture entry cites a file that the agent read.
version: 1
updated: 2026-11-18
hash: f81351b5d172
---
When you add or change an entry of the Current Architecture section, its `evidence`
cites what you read: the source, the commit and the file, `name@commit:path`. Cite only
a file that `read_file` or `search` returned to you in this run. A file that you only
listed does not count.
