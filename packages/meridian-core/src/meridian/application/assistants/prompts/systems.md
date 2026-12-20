---
description: The part of the first prompt of each revise run on a TDD (design, design-details, answer, the owner's revise). It gives the Systems list and how to name the system and the repo of each component.
version: 2
updated: 2026-12-20
hash: f49fff569c99
---
# The Systems

The systems in Meridian, one line for each system: its name, then its modules as
`<module name> (<kind>, repo <repo name>)`. After them come all repos, one line for each as
`<repo name> (<URL>)`. A repo does not belong to a system: any repo can hold the code of any
system.

$systems

When you write the Design Summary, the Design Summary's `system` names the system that
this design changes: a system of this list. When you write a component, `repo` is the repo
where the component's code is built: for `op: change`, the repo that holds the existing
code; for `op: add`, an existing repo or a new one (`repo_op: new`). An existing repo is a
repo name in the Repos part of this list, with `repo_op: existing`. A new repo has a name that
you propose (lower-case letters, digits and `-`) and that no repo has. With no
system in the list, propose a system name, and mark each repo new. Ratify refuses a system
or a repo that is not in the Systems list, and a new repo whose name the system has.
