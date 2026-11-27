---
description: The part of the first prompt that gives the read tools and the sources, each at one commit.
version: 3
updated: 2026-11-26
hash: 29602177f0ec
---
# The source repositories

You have three tools that read the source repositories: `list_files`, `read_file` and
`search`. Each tool reads a source at one commit, `name@commit (remote)`. A source marked "as of the last
fetch" could not be fetched, so it may be behind its remote:

$sources
$skipped
