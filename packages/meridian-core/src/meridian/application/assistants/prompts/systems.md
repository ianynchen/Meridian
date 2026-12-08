---
description: The part of the first prompt of each revise run on a TDD (design, design-details, answer, the owner's revise). It gives the Systems list and how to name the system and the repo of each component.
version: 1
updated: 2026-12-07
hash: 77e4fe0b3554
---
# The Systems

The systems in Meridian, one line for each system: its name, then each of its repos as
`<repo name> (<URL>)`.

$systems

When you write the Design Summary, the Design Summary's `system` names the system that
this design changes: a system of this list. When you write a component, `repo` is the repo
where the component's code is built: for `op: change`, the repo that holds the existing
code; for `op: add`, an existing repo or a new one (`repo_op: new`). An existing repo is a
repo name of the system in this list, with `repo_op: existing`. A new repo has a name that
you propose (lower-case letters, digits and `-`) and that the system does not have. With no
system in the list, propose a system name, and mark each repo new. Ratify refuses a system
or a repo that is not in the Systems list, and a new repo whose name the system has.
