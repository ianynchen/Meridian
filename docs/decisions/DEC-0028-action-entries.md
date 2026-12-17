---
id: "DEC-0028"
title: "Each action of the agent has one entry with its data and its steps"
status: accepted
date: 2026-12-16
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian]
---

# DEC-0028 — One entry for each action

## Context

An action is one job that an agent does on a document, for example `options`, `design` or `plan`.
The code and the settings call its name a *verb*.

To add an action, a person changed about eight places: a migration, two lists in the CLI
configuration, the shipped limits, a start method, the section tables, the branches in
`assistants/revise.py`, and the words in the portal. Nothing said when one was forgotten: the portal
had no words for `lookup`, so it showed "The agent is drafting…". Nine actions shared one function
with 35 comparisons of their names, so a change for `plan` could break `design`.

## Decision

The owner decided on 2026-12-16:

1. **An entry holds its data and its own steps.** The table `ACTIONS`
   (`application/assistants/actions/table.py`) has one entry for each action. An `Action` gives the
   agent type, the limits and the status words. A `WritingAction`, an action that suggests changes to
   a document, also gives its steps: whether it may start, its note, its phase, its sections, its
   checks and its save. Each step has a default, the behaviour of `revise`. The shared run code calls
   the steps and does not know the name of an action.
2. **The database no longer lists the action names.** Migration 0047 removes the CHECK on
   `agent_run.verb`. The service refuses a name with no entry before it writes the run
   (`unknown action 'simplfy'`).

A question about a run that exists, for example "was there a review after this fix?", is about one
certain action, and a new action does not change it. It uses `RunRow.is_a`.

Two tests hold this. `tests/architecture/test_action_names.py` fails when product code outside the
entries compares a verb with the name of an action. `apps/meridian-cli/tests/test_made_up_action.py`
adds a made-up action to the table, and runs it from the settings file to the API.

The design: `docs/superpowers/specs/2026-12-16-action-entries-design.md`.

## Reasoning

The rules of one action are in one place, so they can be read, tested and changed without the rules
of the others.

## Options considered

- **A: Data only.** Not adopted: a new kind of rule still changes the shared run code.
- **B: Data and steps.** Adopted (owner).
- **C: B, with the routes and the buttons.** Not adopted now: it is a large change of the page, and it
  can build on B.
- **Keep the list of names in the database.** Not adopted: each new action would need a migration.

## Consequences

- To add a writing action:
  1. Write its `WritingAction` in a module of `assistants/actions/`: name, agent type, words, note
     and sections.
  2. For a rule of its own, make a subclass and override the step that the rule belongs to. An own
     `check` adds the findings of `super().check`, else the sections are not checked.
  3. Add the entry to `_ENTRIES` in `table.py`, and a new module to the contract `runner chain`.
  4. Add the name to the lists that people read: `docs/meridian.example.toml`, and the expected
     names, words and agent types in `packages/meridian-core/tests/unit/test_action_table.py`.
     Tests fail until each list has it. The settings, the limits, the run, the status words and the database need no other change.
  5. Start it with `DraftRunner.start_action(document_id, name)`; a button needs a route of its own.
- An action with its own run code (`review`, `research` and others) has an entry for its data only.
- The database no longer refuses a wrong name that a person writes with SQL.
