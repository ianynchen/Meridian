---
id: "DEC-0025"
title: "A research run on a PRD gets the source tools, read_items and the web tools"
status: accepted
date: 2026-12-02
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:research, concept:web-access]
supersedes:
  - {id: "DEC-0023", part: "ruling 1's 'PRD and FRD runs keep no tools and the deny-all broker' for the research verb only: a research run on a PRD gets the source tools, read_items and the web tools; every other PRD and FRD run keeps no tools"}
---

# DEC-0025 — A research run on a PRD gets the source tools, read_items and the web tools

## Context

DEC-0023 ruling 1 says "PRD and FRD runs keep no tools and the deny-all broker". The
research design (`docs/components/research.md` §4.7, MERIDIAN-117, owner decisions of
2026-12-01) adds a research run before a PRD's first draft. A research run must read the
web and, for the `existing` subject, the named sources, or it finds nothing.

## Decision

1. **A `research` run on a PRD gets the tools of a research run on a TDD:** the source
   tools (`list_files`, `read_file`, `search`) for the `existing` subject when sources are
   named, `read_items`, and the web tools when `[agents] web_lookups` is on (DEC-0024).
2. **Every other PRD and FRD run is as before:** the draft, revise and review runs keep no
   tools and the deny-all broker. The draft gets the claims in its prompt, as text.

Example: a new PRD "order tracker" with the source `app`. Its research run has the
subjects `features`, `domain`, `pitfalls` (web) and `existing` (local, reads `app`). The
first draft then gets the checked claims in its prompt and has no tool.

This supersedes ruling 1 of DEC-0023 for the `research` verb only.

## Reasoning

The draft must rest on facts that code checked, not on the model's memory. Only a run
with tools can find and cite them. The draft itself needs no tool: the claims are in its
prompt, so the rule of DEC-0023 stays for it.

## Consequences

- A new PRD sends search queries to the web before its draft. The queries use general
  terms only (the research prompts; DEC-0024).
- The owner can skip the research of a new PRD with a reason; each first draft then
  carries one `skipped` claim for each subject.

## Revisit triggers

- A PRD draft needs a fact that its research did not find, and a tool in the draft would
  have found it.
