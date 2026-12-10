---
id: "DEC-0026"
title: "Meridian runs the development stage: coding, reviews, pull request, and the owner's merge"
status: accepted
date: 2026-12-09
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:waypoint, component:tradewind]
supersedes:
  - "DEC-0002"
  - {id: "DEC-0018", part: "ruling 'built-in tools off, an empty folder outside any Git repository' for coding sessions only: a coding session of the development stage has Claude Code's file and shell tools in its own clone of the repository, with the Bash sandbox on, read deny rules, a credential-free environment and policy rules that refuse push, merge and branch deletion; every other agent run keeps DEC-0018 and DEC-0023"}
---

# DEC-0026 — Meridian runs the development stage

## Context

DEC-0002 (2026-09-03) kept code work out of Meridian. Meridian made tickets, and Waypoint
supervised the coding agent against a local working tree. FR-4.4 said "Meridian MUST NOT
supervise code work directly".

Meridian now ends at tickets (MERIDIAN-145). The next step is the code. The owner wants one
place from the work order to the merge.

## Decision

The owner's ruling (2026-12-09): "Meridian starts the coding agent. Forget about waypoint.
Everything happens in Meridian, coding code review, PR review, all the way until merge."

1. Meridian starts a coding agent on a ready work order, in its own local clone of the work
   order's repo, through Tradewind.
2. Meridian reviews the change before a pull request exists, opens the pull request, reviews it,
   and lets the agent fix or dispute each finding.
3. Code computes the verdict. The owner merges from a Meridian page. Meridian then closes the
   ticket and starts the work orders that waited on this one.
4. Least privilege is enforced by code and by the OS sandbox: the agent only commits. Meridian's
   code pushes, opens the pull request and merges on the owner's press. The agent cannot push,
   merge, approve, or delete a branch.
5. Ticket status flows from Meridian to the tracker (comment, pull request link, close on merge).
   This turns FR-4.3 around: Meridian is the source, not the reader.

The design: `docs/superpowers/specs/2026-12-09-development-stage-design.md`.

## Reasoning

1. **One record.** The work order, its criteria, the low-level TDD and the reviews are all in
   Meridian. A second system would copy them and drift.
2. **DEC-0002's cost reason is gone.** It said local Claude Code runs on the owner's
   subscription, and hosted agents through Tradewind bill per token. Meridian also runs on the
   owner's machine, and Tradewind uses the owner's subscription. The coding agent runs locally, in
   the owner's working trees.
3. **DEC-0002's revisit trigger is met in substance.** It said to decide again when supervised
   execution must run headless. Meridian's coding run is headless: no person drives the agent.
4. **Waypoint's controls are kept as rules, not as a second system.** The iteration cap, the
   findings that cannot slip, and the green-check gate become Meridian's fix-loop cap, its finding
   records, and its verdict computed by code.

## Options considered

- **A: Meridian runs the development stage.** Adopted (owner).
- **B: Keep DEC-0002; Waypoint takes the tickets.** Not adopted: two systems hold one flow, and
  the owner reads the result in two places.

## Consequences

- DEC-0002 is superseded. FR-4.4 is replaced: "Meridian supervises code work through its
  development stage (DEC-0026)." FR-4.1a's completion gate (a criterion marked `completes` needs a
  named test) moves from Waypoint into Meridian's verdict; a work order's criteria come through its
  `proof` scenarios. FR-4.2: Meridian's coding agent gets its context in a brief from the record.
- The PR-time Sextant diff gate (a DEC-0002 consequence) becomes a later Meridian ticket.
- Waypoint has no role in Meridian's flow. Its repo stays as it is.
- Tradewind gets a session option for built-in tools and the sandbox (its own ticket).
