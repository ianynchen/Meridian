---
description: The sources part of a research session's first prompt. It gives the read tools and each source at one commit.
version: 1
updated: 2026-12-02
hash: f5aa782e52cf
---
You have three tools that read the source repositories: `list_files`, `read_file` and
`search`. Each tool reads a source at one commit, `name@commit (remote)`. A source marked
"as of the last fetch" could not be fetched, so it can be behind its remote:

$sources

You can read the items of the document and of its parents in full with `read_items`.
