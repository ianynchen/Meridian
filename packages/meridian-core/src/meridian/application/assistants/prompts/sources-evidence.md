---
description: The rule that each Current Architecture entry cites a file that the agent read.
version: 2
updated: 2026-11-26
hash: 8f617129b5af
---
When you add or change an entry of the Current Architecture section, its `evidence`
cites what you read: the remote, the commit and the file, `<remote>@<commit>:<path>`, for
example `github.com/acme/shop@4f2a91c:cart/store.py#L12-L30`. Cite only a file that
`read_file` or `search` returned to you in this run. A file that you only listed does not
count.
