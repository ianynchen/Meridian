# One entry for each action (MERIDIAN-200)

Parent: MERIDIAN-194. Approved by the owner on 2026-12-16, with the patch version bump.

The owner decided on 2026-12-16: (1) an entry holds its data and its own steps (option B);
(2) the database no longer lists the action names.

An **action** is one job that an agent does on a document, for example `options`, `design` or
`plan`. The code and the settings call its name a *verb*. These names stay.

## Why

To add an action today, a person changes about eight places: a migration, two lists in the CLI
configuration, the shipped limits, a start method, the section tables, the branches in
`assistants/revise.py`, and the words in the portal. Nothing says when one is forgotten. Example:
the portal has no words for `lookup`, so it shows "The agent is drafting…".

Nine actions share one function, `_ReviseRuns.run_revise`: `revise`, `detail`, `describe`,
`options`, `design`, `design-details`, `low-level-design`, `plan` and `plan-fix`. `revise.py`
has 35 comparisons of action names, and flags set from a name (`rounds`) add more branches. The
rules of one action lie between the rules of the others, so a change for `plan` can break `design`.

## Goals

1. A new action that suggests changes to a document is one entry: the settings, the limits, the run
   and the status words need no other product change.
2. The shared run code does not know the name of any action.
3. A test fails when goal 1 or 2 is broken.

## Non-goals

- No change of prompts, checks, settings keys, routes or stored runs. The only visible change is the
  right text for `lookup`.
- A new action that a person starts from the portal still needs a route and a button: each button has
  its own place and conditions on the page.
- The actions with their own run code (`review`, `research`, `extract` and others) keep that code.
  They get an entry for their data only.
- Speed. This change makes nothing faster or slower; MERIDIAN-128 and 197 do that.

## Design

### 1. The entry

A new package, `application/assistants/actions/`, has one table, `ACTIONS`: name → entry.

**`Action`: the data.** Every name has one.

| Field | Replaces |
|---|---|
| `name`, `agent_type` | `RUN_VERBS`, `SESSION_VERBS`, `VERB_TYPES` in the CLI's `config.py` |
| `limits` | `SHIPPED_LIMITS` in `budget.py` |
| `kind`: a document run, a session inside a run, or work of the development stage | the split between the two sets above |
| `doing`, `noun` (for example "writing the plan", "plan run") | `WORDS` in `runStatus.ts` |
| `next_follows`: the next run starts by itself | the test for `builder` and `consistency` in `keepsPolling` |

**`WritingAction(Action)`: the data and the steps.** The nine actions above have one each, in a
module of its own.

| Step | What it answers | Example |
|---|---|---|
| `refusal` | May the action start on this content? | `design`: "Architecture Options has no chosen item" |
| `note` | What is the agent asked to do? | `plan`: the plan note with the checks |
| `phase` | Which phase does the content ask for? | `design`: a round that asks, or the design |
| `prompt_parts` | Which parts follow the document, in which order? | `plan`: the owner's answers |
| `scope` | Which sections may it change? | `options`: the choice section |
| `check` | What is wrong with the answer? | `design-details`: more than one suggestion |
| `save` | How is the answer stored, and which result text does the page show? | `design`: as a round |

Each step has a default, which is the behaviour of `revise`. So a simple action gives only its data,
its note and its sections:

```python
SIMPLIFY = WritingAction(
    name="simplify",
    agent_type="editor",
    doing="simplifying the text",
    noun="simplification",
    note=simplify_note,
    scope=("design-summary",),
)
```

A step gets one `RunContext`: the document, its type, the stored content, the phase and what the
first prompt read. It replaces the variables that `first_prompt` sets and `submit` reads today.

### 2. The shared run code

`run_revise` keeps the order and what is the same for all: build the prompt, run the turns, check,
save. It calls the steps of the action it is given.

These rules depend on the kind of run or on the content, not on a name, so they stay shared: the
evidence check, the coherence check, an answer run on one item, a consistency fix, and the tool limit.

What `design` and `low-level-design` have in common goes into one module for rounds, which both use.

### 3. The start

`runner.start_action(document_id, name)` starts any writing action that needs no input from the
owner. `start_design`, `start_design_details`, `start_low_level_design`, `start_options` and
`start_plan` become one-line calls of it, so the routes do not change. `start_describe` and
`start_details` take an input (the sources, the feature), so they keep their own method.

### 4. The names

- **CLI and settings page:** the permitted names and the agent types come from `ACTIONS`. A wrong
  name in `[agents.verbs]` still stops the start with the same message.
- **Limits:** one complete table of limits comes from the entries and the settings. The runner, the
  engine and the development stage all get that table.
- **API:** `RunOut` gets `doing`, `noun` and `next_follows`. The portal reads them, and `WORDS` goes
  away. A row whose name has no entry (an action that was removed later) gets its name as the words.
- **Settings page:** its help texts stay in the portal. An action without a text already shows its
  name in plain words.

### 5. The database

Migration `0047` removes the CHECK on `agent_run.verb`. Its rollback puts the list back as
`NOT VALID`, as the migrations before it do.

`AuthoringService.start_run` then refuses a name that has no entry, before it writes the row:
`unknown action 'simplfy'`. `authoring` is below `assistants` in the package order (DEC-0027), so it
cannot import the table. The runner gives it the names when it is built
(`service.use_actions`), as `serve.py` does for the repo names. A service without a runner, which
only tests have, does not check.

**What we lose:** the database no longer refuses a wrong name that a person writes with SQL.

### 6. Questions about past runs stay

About ten comparisons ask about the history, for example "was there a review after this fix?"
(`coordinator.py`). Such a question is about one certain action, and a new action does not change it.
They move to one helper, `is_run(row, REVIEW)`, so that the test of §7 can be strict.

This is a small addition to the ticket, which counts all comparisons together.

## Proof

1. **The prompts do not change.** Before any move, the full prompts, the system text, the tools and the
   output schema of each session in the present runner tests are recorded. They cover the nine actions in
   each phase. They must stay equal, byte for byte, without the ids and times, which differ in each run.
   The record is a tool of the branch and is not kept.
2. **One entry is enough.** A test adds the made-up `simplify` to `ACTIONS` and nothing else. It sets a
   limit for it in the settings file, starts it with `start_action`, refuses a first answer through its
   own `check`, stores the second, and reads its words from the API. It uses the real service and a
   real Postgres; only the model is a fake.
3. **No names in the run code.** An architecture test reads the product code with `ast`. It fails on a
   comparison of an action name outside `actions/` and the helper of §6. It has one sample that it must
   report and one that it must not.
4. **Every entry is complete.** A test checks that each action has words and an agent type.
5. The present tests pass, and no assertion on behaviour changes. A test that reads a moved private
   table (`test_low_level_phase.py`) reads it at its new place.
6. The full gate passes.

## Order of the work

One branch and one PR:
1. The record of the prompts (proof 1).
2. `ACTIONS` with the data; the CLI, limits and API read it.
3. The migration and the check in the service.
4. The steps: one action at a time, from `revise` to `low-level-design`. The tests are green after each.
5. The strict test, the made-up action, and the documents: DEC-0028, `ARCHITECTURE.md`, `CHANGELOG.md`.

## Options considered

- **A, data only.** Not chosen: a new kind of rule still changes the shared code.
- **B, data and steps.** Chosen by the owner.
- **C, B with routes and buttons.** Not now: it is a large change of the page. It can build on B.
- **Keep the list in the database.** Not chosen: each new action would still need a migration.

## Risks

- **A moved rule changes the behaviour of an action.** This is the real risk: `revise.py` has 2002
  lines. Proof 1 covers the prompts, and the present tests cover the checks. Where a branch that moves
  has no test, the test is written first.
- **The rollback of `0047`** keeps old rows with new names, because the list comes back as `NOT VALID`.

## Version

By GUIDELINES §11 a refactoring does not bump. The new text for `lookup` is a small fix, so I propose a
patch bump, for the owner to confirm.

## Found on the way

`code-review` has shipped limits, but it is in no list of the CLI, so `[agents.verbs.code-review]`
is refused. Its entry keeps this as it is. If the owner wants to set its limits, that is its own ticket.
