---
id: "DEC-0023"
title: "A describe run reads the source repositories that meridian.toml names, through three read tools"
status: accepted
date: 2026-11-17
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:tdd]
supersedes:
  - {id: "DEC-0018", part: "ruling 2's 'keeps the built-in tools off, uses a deny-all permission broker' for the describe verb only: a describe run has Meridian's three read tools over the sources named in meridian.toml, read through Git at a pinned commit, with a broker that allows only them; every other agent turn keeps no tools and the deny-all broker"}
---

# DEC-0023 — A describe run reads the source repositories that meridian.toml names, through three read tools

## Context

DEC-0018 isolated every Meridian agent turn: built-in tools off, a deny-all
permission broker, an empty folder. That was right for the PRD and FRD
journey, where the agent reads only the text in its prompt.

The high-level TDD needs the current system. The agent that describes the
current architecture must read code. Without that, the operator writes
every Current Architecture entry by hand. The high-level TDD design asks for
"read-only source access" over one or more repositories (owner decision 8).

## Decision

The owner's ruling (2026-11-17): "A, and maybe more repos" (option A of the
high-level TDD design, over one or more repositories).

1. **A `describe` run, and only a `describe` run, has three tools:**
   `list_files`, `read_file` and `search`. They are Meridian's own tools,
   not the built-in tools of the engine, which stay off.
2. **The tools read the source repositories that `meridian.toml` names**
   (`[[sources]]`, each with a `name` and a `path`). The operator chooses
   which of them a run reads. A request never carries a path.
3. **The tools read through Git at one commit.** The commit is recorded at
   the start of the run. The tools read the object store of that commit, not
   the file system. A file that Git does not track (for example `.env`) and
   a path outside the repository cannot be read.
4. **The permission broker allows only these three tools** and counts the
   calls. At 60 calls it refuses each further call. All other agent turns
   keep no tools and the deny-all broker.
5. **Every run keeps the rest of DEC-0018:** isolation mode, built-in tools
   off, and an empty scratch folder outside any Git repository.

Example: the operator names `shop` in `meridian.toml`. A describe run on
the TDD reads `shop@3f2a9c1`. The agent can read `app.py` of that commit.
It cannot read `../outside.txt`, nor an `.env` file in the checkout.

## Reasoning

The agent is untrusted input. Git gives one boundary that the code can
check: the commit tree. A path in the tree is a tracked file at a known
state. The evidence of each entry (`<source>@<commit>:<path>`) points to the
same state, so an entry can be checked, and it shows its age.

A broker that allows three named tools keeps the second layer of DEC-0018
alive: a call to any other tool is refused.

## Options considered

- **A: three read tools over the named repositories.** Adopted.
- **B: no source access; the operator writes the entries by hand.** Not
  adopted: the agent then helps with nothing at the first TDD step.
- **C: give the agent the built-in file tools in a folder with a copy of
  the code.** Not adopted: the built-in tools are wide, and a copy has no
  commit to cite.

## Consequences

- `meridian.toml` gains `[[sources]]`. The path must be the top of a Git
  repository, or `meridian serve` does not start.
- A describe run can read any tracked file of a source that the operator
  chose, and so can send its text to the model. The operator decides which
  repositories to name.
- Recorded, not designed for (low probability): git output is not bounded
  before the cut, and a search in a very large repository holds its output
  in memory; a file name that contains `:N:` can mislead the parsing of
  search hits; git error text with the operator's absolute paths can reach
  the agent.

## Revisit triggers

- A second verb needs source access.
- A source is too large for 60 tool calls to describe.
