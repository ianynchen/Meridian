# What a run reads: decisions by module and system (MERIDIAN-222)

Short design. It applies the section "What a run reads (piece 4)" of
`2026-12-20-systems-modules-decisions-design.md` and records the owner's decisions of 2026-12-22.

## Intent

A run gets the decisions that apply to the thing it works on, all of them, and no others.

Today the review run and the research run of a TDD get the newest 50 promoted and the newest 50
provisional decisions of all modules. The authoring run and the coding run get none. Example: the
review of the low-level TDD for the "Converter adapter" gets a decision about the "Ledger" module,
and it misses decision number 51 of its own module.

## Goals

1. One component selects the promoted decisions in force for a run: those of its modules and
   systems, plus the decisions that are not pinned yet (the transition). No limit by age.
2. All document runs and the coding run get that list in their prompt (owner: option B).

## Not in this work

- The code review run reads the list in MERIDIAN-223, with its findings `obeyed` / `not obeyed`.
- A decision that applies to everything, who reads a decision (design, code), and "New decision"
  by hand: MERIDIAN-239. It adds its rules in the one component of goal 1.
- The provisional decisions in the review prompt stay as they are today (newest 50). They have no
  subject in Binnacle before promotion. (My call.)

## What each run selects by

| Run | Modules and systems |
|---|---|
| Research, authoring, review of a low-level TDD | the module of its component, and each system that lists that module |
| The same runs of a TDD | its system, and the modules of its components, from its latest revision |
| Coding run of a work order | the module of the work order's component, and each system that lists it |
| The same runs of a PRD or FRD | the system and modules of the first ratified TDD below it, when one exists |

A TDD also gets the decisions of each other system that lists one of its modules; a low-level TDD
also gets the decisions of its parent TDD's system.

Each run also gets the not-pinned decisions. A PRD or FRD with no ratified TDD gets only the
not-pinned decisions. (My call: the earlier design said "else none"; the not-pinned decisions go to
all runs during the transition, so a PRD run gets them too.)

A low-level TDD changes: today its scope has the system of the parent TDD; now it has each system
that lists its module.

## Approaches

- **A. Select in Meridian (chosen by the owner).** `DecisionSweep.promoted_for(ids)` exists: it
  reads all promoted decisions in force to the end and keeps those with a subject in `ids` and
  those that Meridian counts as not pinned. One rule for "not pinned" in the page and in the runs.
  Cost: each run reads all promoted decisions. Correct for hundreds; slow for tens of thousands
  (recorded in MERIDIAN-230).
- **B. One Binnacle `relevant(subject=…)` call for each module and system** (the earlier design).
  Rejected: Binnacle counts a decision with a subject of another kind (written by
  `meridian decisions ingest` from a file) as pinned, so no run gets it, while Meridian shows it in
  "Not pinned".
- **C. A Binnacle search over several subjects (FR-6.1a).** Rejected for now: a Binnacle release
  first, and the size that needs it is far away.

## Design

- **`RunDecisions`** (new, `application/decisions/for_run.py`): the only place that answers "which
  decisions does this run read". Two methods, each returns `list[Decision]`, newest first:
  `for_document(document_id)` and `for_work_order(tdd_id, component)`. It finds the ids with
  `DocumentScopes` and calls `promoted_for`. With no sweep configured it is not built, and the
  prompts say that no decision store is configured, as the review does today.
- **`DocumentScopes`** gets the rules of the table: the systems that list a module
  (`SystemStore.systems_of_modules`), the PRD/FRD rule (`AwaitingDesign.design_of`), and the scope
  of a work order's component.
- **`DecisionSweep.context()` is removed.** The review and the TDD research call `RunDecisions`.
  The review reads its provisional list with one small method that does only that.
- **The prompt.** One line for each decision, as today: `- <id>: <outcome> (context: <scenario>)`.
  The review and the research keep their parts; the stale words "of the architecture domain" go.
  The authoring prompts (PRD, FRD, TDD, low-level TDD) and the coding prompt get one new part
  each: the list, and one sentence: the work must obey each decision, and when it cannot, it must
  say which decision and why. An empty list gives the part "no promoted decision applies".
  (My call: the full line, not Binnacle's compact form. The compact form cuts the decision at 200
  characters and has no context. The length of the list in a prompt is not limited now; recorded
  in MERIDIAN-230.)

## Left to the builder

The names of the prompt files, the wiring in `app.py` and `serve.py`, the test layout.

## Checks

- DB tests of `RunDecisions`: a decision of another module is not in the list; decision 51 of the
  module is; a not-pinned decision is; a discarded decision is not; a low-level TDD whose module is
  in two systems gets the decisions of both.
- A test for each run kind that the prompt has the lines.
- Not checked by a test: how the new part changes what an authoring agent or a coding agent
  writes. That needs a trial run.

## Addition: planning, the review's conflict rule, and the coder's stop (owner, 2026-12-22)

The owner's point: a conflict with a decision must be found in design and planning first. The
coding run is the safety net. Three gaps in the design above:

1. **Planning reads nothing.** The table of runs left out the plan and the integration plan, by
   mistake: the owner's option B is all runs.

   | Run | Modules and systems |
   |---|---|
   | Write, fix and review of a plan | those of its low-level TDD |
   | Write, fix and review of an integration plan; the review of all plans | those of its TDD |

   The runs get the same parts as the other documents. When the plan is wrong, the finding is on
   the plan. When the parent design itself does not obey the decision, the plan cannot correct it:
   the finding goes on the item of the parent (`parent_item`), as for any fault of the design.
   The review of all plans puts it on the item that must change, as its other findings.
   When the owner rejects, defers or overrules a finding on the parent, the next prompts of the
   document show it with the owner's reason, so that it is not raised again.
2. **A conflict with a promoted decision does not hold Ratify.** The prompt says "blocking", but
   the quote rule of the review sets a `conflict` advisory unless both quotes are in the document
   or its ancestors, and a decision is in neither. The lines of the decisions in the prompt become
   valid for the second quote of a `conflict`, and only for that. The rating pass does not rate a
   conflict that quotes a decision of the prompt, promoted (blocking) or provisional (advisory):
   its rating is a rule, not a judgement (as `goals-fit`).
3. **The coding run stops.** When it cannot do what the work order asks and also obey a decision,
   it commits the finished work and stops with `design_gap`, and the gap names the decision and
   the reason. When it can do both, it does both and goes on. An owner's answer about a decision
   (the part "Answers" of the brief) wins over the decision, so the run does not stop twice.

Not here: a decision that is promoted after a document is ratified does not start a review of that
document (MERIDIAN-243). The coding run finds it.
