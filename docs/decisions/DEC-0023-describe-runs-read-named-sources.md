---
id: "DEC-0023"
title: "Agent runs on a TDD read the source repositories that meridian.toml names, through three read tools"
status: accepted
date: 2026-11-17
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:tdd]
supersedes:
  - {id: "DEC-0018", part: "ruling 2's 'keeps the built-in tools off, uses a deny-all permission broker' for agent runs on a TDD only: every agent run on a TDD has Meridian's three read tools over the sources named in meridian.toml, read through Git at a pinned commit, with a broker that allows only them; PRD and FRD runs keep no tools and the deny-all broker"}
---

# DEC-0023 — Agent runs on a TDD read the source repositories that meridian.toml names, through three read tools

## Context

DEC-0018 isolated every Meridian agent turn: built-in tools off, a deny-all
permission broker, an empty folder. That was right for the PRD and FRD
journey, where the agent reads only the text in its prompt.

The high-level TDD needs the current system. The agent must read code to
describe the current architecture. If it cannot, the operator writes every
Current Architecture entry by hand. The high-level TDD design asks for
"read-only source access" to one or more repositories (owner decision 8).

## Decision

The owner's ruling (2026-11-17): "A, and maybe more repos" (option A of the
high-level TDD design, over one or more repositories). The owner's second
ruling (2026-11-17), on which runs get the tools: "No for now for PRD and
FRD. Just for TDD only for now. We can adjust later".

1. **Every agent run on a TDD has three tools:** `list_files`, `read_file`
   and `search`. This includes describe, revise, answer and review runs.
   They are Meridian's own tools. The built-in tools of the engine stay off.
   PRD and FRD runs keep no tools and the deny-all broker.
2. **The tools read the source repositories that `meridian.toml` names**
   (`[[sources]]`, each with a `name` and a `path`). For a describe run, the
   operator chooses the sources. Other runs read all of them. A request
   never carries a path.
3. **The tools read through Git at one commit.** The run records the
   commit when it starts. The tools read the object store of that commit.
   They do not read the file system. They cannot read a file that Git does
   not track (for example `.env`), or a path outside the repository.
4. **The permission broker allows only these three tools** and counts the
   calls. At 60 calls, it refuses each further call.
5. **Each Current Architecture entry from the agent cites what the run
   read** (`<source>@<commit>:<path>`). Meridian refuses an entry that cites
   a file the run did not read. If a TDD run has no tools (no source),
   Meridian refuses each agent change that adds or replaces an entry in that
   section. A delete stays allowed.
6. **Every run keeps the rest of DEC-0018:** isolation mode, built-in tools
   off, and an empty scratch folder outside any Git repository.

Example: the operator names `shop` in `meridian.toml`. A run on the TDD
reads `shop@3f2a9c1`. The agent can read `app.py` of that commit. It cannot
read `../outside.txt` or an `.env` file in the checkout.

## Reasoning

The agent is untrusted input. Git gives one boundary that the code can
check: the commit tree. A path in the tree is a tracked file at a known
state. The evidence of each entry (`<source>@<commit>:<path>`) points to the
same state. Thus Meridian can check an entry, and the entry shows its age.

A revise or a review on a TDD can change or judge Current Architecture
entries too. Without the tools, such a run cannot check an entry against
the code.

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
- A run on a TDD can read any tracked file of a source, and can send its
  text to the model. The operator decides which repositories to name.
- Recorded, not designed for (low probability):
  - Meridian does not limit git output before the cut. A search in a very
    large repository holds its output in memory.
  - A file name that contains `:N:` can mislead the parsing of search hits.
  - Git error text with the operator's absolute paths can reach the agent.

## Revisit triggers

- A PRD or FRD run needs source access.
- A source is too large for 60 tool calls to describe.
