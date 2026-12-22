---
description: The first prompt of a pin-propose turn. It gives a batch of decisions, the systems and modules, and the domains.
version: 3
updated: 2026-12-22
hash: 1094a9734958
---
# The decisions

Each decision has its id, its decision, its context, its domain today and its hints (other
references that it has).

$decisions

# The systems and modules

Each has its name and its kind. A module also has the system or systems that it belongs to:
one module can belong to more than one system.

$entries

# The domains

Each domain has its name and its definition.

$domains

# What to do

Give one answer for each decision above: `systems`, `modules`, `domain`, `new_domain` and
`reason`.
