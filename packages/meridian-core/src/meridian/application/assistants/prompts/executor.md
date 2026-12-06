---
description: The first prompt of an executor session. It gives one work order, the plan summary, the work orders that are done before it, and the design with the items that the work order names in full.
version: 2
updated: 2026-12-06
hash: af4f5d9117f4
---
# The work order

The work order that you must build, as JSON. `builds` names the items of the design that it
makes, `follows` the Design Decisions that it must keep, and `proof` the scenarios that
must pass after it.

$work_order

# The plan summary

$summary

# The work orders that this one depends on

Each is merged before this one. The list gives what each built; you can use it. An empty
list `[]` means that this work order depends on no other.

$before

# The design

The $parent_type of the $whole. The items that the work order names are in full, with
the items that its scenarios name. Each other item is one outline line. Read an item with
`read_items` when you need its full text.

$design

# What to do

List each question that you would have to guess to build this work order, in `questions`.
