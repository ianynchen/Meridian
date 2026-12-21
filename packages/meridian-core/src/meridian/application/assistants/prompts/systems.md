---
description: The part of the first prompt of each revise run on a TDD (design, design-details, answer, the owner's revise). It gives the Systems list and how to name the system and the module of each component.
version: 3
updated: 2026-12-21
hash: 520534e0b61f
---
# The Systems

The systems in Meridian, one line for each system: its name, then its modules as
`<module name> (<kind>, repo <repo name>)`. A system or a module with the word `planned` has a
ratified design and no code yet. The line `In no system:` gives the modules that no system
has. After them come all repos, one line for each as `<repo name> (<URL>)`. A repo does not
belong to a system: any repo can hold the code of any system.

$systems

When you write the Design Summary, `system` names the system that this design changes, and
`system_op` says if it is in this list (`existing`) or not yet (`new`: propose a name). When
you write a component, `module` is the module of this list that holds the component's code,
and `module_op` says if it is in this list (`existing`) or not yet (`new`). For `op: change`,
it is the module that holds the existing code. A new module has a name that you propose and
that no module has, and it needs `repo`: the repo where its code is built, with
`repo_op: existing` for a repo of this list, or `repo_op: new` for a repo name that you propose
(lower-case letters, digits and `-`) and that no repo has. An existing module needs no `repo`.
Two components can have the same module. Ratify refuses a name that is marked `existing` and
is not in this list, and a name that is marked `new` and is in this list.
