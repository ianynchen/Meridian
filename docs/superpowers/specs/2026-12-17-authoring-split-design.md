# The Split of `AuthoringService`: Design (MERIDIAN-199)

Parent: MERIDIAN-194. The owner chose approach B on 2026-12-17: split only where the code is
already almost separate. Each part below gets its own build ticket and its own PR.

The numbers are from the code after MERIDIAN-197 (PR #176).

## Problem

- `AuthoringService` is one class of 3,290 lines and 137 methods. About 570 lines are four groups
  that use the rest only through a few reads: the research, the review of all plans, the evidence
  and the run records.
- The review run builds its first prompt in one function of 146 lines. To add a part to the prompt,
  a developer must read all of it. The other side of the same run (the check of the answer) is
  already a table of tasks.
- `DraftRunner` has 17 parameters. Eleven of them are switches and limits. A new switch changes the
  constructor, the three classes that it passes the switch to, and `serve`.

## Goals

1. Each of the four groups is a class in its own module that does not import `authoring/service.py`.
2. A class that needs only one group takes only that group. Example: the research run takes the
   research service, not all 137 methods.
3. A new part of the review prompt is one entry in a table.
4. A new switch of the runner is one field of one settings object.
5. A test fails when goal 1, 3 or 4 is broken.

## Non-goals

- No change of behaviour, of a route, a response, a message, a prompt text, the portal or the
  database.
- The core stays one class: create, submit, save, suggestions, Accept, Ratify and its gate, the
  items, the proposals. Accept and Ratify share the amendment code, so they stay together.
- No split of the store or of its port `DocumentStore`.
- `run_revise` (199 lines) does not change. Its prompt parts already come from `WritingAction`.
- The constructor `AuthoringService(store, declaration)` does not change (about 108 uses).

## Design

```
content.py (functions, no store)        reads.py: DocumentReads (reads only)
      ^            ^                          ^
research.py   evidence.py   plan_review.py   runs.py: RunRecords
      ^            ^             ^              ^
                 service.py: AuthoringService (the core)
```

An arrow means "is imported by". No module in the upper two rows imports `service.py`.

### Part 1. Shared code, and the research service

**`authoring/content.py`: the rules of content that need only the declaration.** These methods of
`AuthoringService` read no database. They become functions with the declaration as a parameter:
`_new_revision`, `_current`, `_checks`, `_new_failures`, `_item_threads`, `_amendment`, and the
module functions `_item_ids` and `_require_plain`.

**`DocumentReads` gets the reads that the new services need.** `_document` becomes the public
`document` (60 uses). `ancestors`, `_ancestors`, `_parent`, `_parent_ratification`, `_tdd_documents`
and `_tdd_latest` move to it with no change of their rules.

**`authoring/research.py`: `ResearchService(reads, store, declaration)`.** It gets the research
methods (`research_base`, `store_research`, `skip_research`, `skip_by_rule`, `creation_skip`,
`skip_reasons`, `research_check`, `check_skip` and their private helpers) and `ResearchCheck`.

The core has one link to the research: `submit_draft` adds the `skipped` claims to a first draft.
That code (`_skipped`) becomes a function in `research.py` that takes the ancestors' item ids as a
parameter. The core calls the function. The research service does not call the core.

### Part 2. Evidence, the review of all plans, the run records

- **`authoring/evidence.py`: `EvidenceService(reads, store, declaration)`**: `evidence_gaps`,
  `attach_evidence`, `insert_evidence_checks`, `verified_evidence`, `open_evidence_findings`,
  `latest_evidence_checks`.
- **`authoring/plan_review.py`: `PlanReviewService(reads, store, declaration)`**: `tdd_item_homes`,
  `review_sources`, `system_review_status`, `store_system_review`, `system_review_threads`. The gate
  of Ratify asks it for the status of the review; `raised_elsewhere` stays in the core and uses
  `DocumentReads`.
- **`authoring/runs.py`: `RunRecords(store)`**: `start_run`, `succeed_run`, `fail_run`,
  `add_run_usage`, `fail_running_runs`, `get_run`, `runs_for`, `running_runs`, and `use_actions`.

**How a caller gets a service.** The core makes the three services from its own store and gives them
as fields: `service.research`, `service.evidence`, `service.plan_review`. The old methods go away:
there is one way to call.

```python
await service.skip_research(document_id, reason, actor)            # today
await service.research.skip_research(document_id, reason, actor)   # after
```

So no constructor changes, and the runner passes `service.research` to the research run. About 49
calls change for the research, 17 for the evidence, 44 for the review of all plans.

**`AuthoringService` inherits from `RunRecords`**, as it does from `DocumentReads`. The run methods
have about 500 calls, 417 of them in tests. A field (`service.runs.start_run(...)`) changes all of
them and gives no more separation: a class that needs only the run records takes `RunRecords` in
both cases. This is the one place where I do not follow "in the same way as the work queue".

### Part 3. The review prompt as a table of parts

Today `first_prompt` adds up to eight parts to the prompt, each behind its own `if`:

| # | Part | When |
|---|---|---|
| 1 | The source repositories | the run has sources |
| 2 | The evidence to read, and the statements that need a cite | the type has the criterion `verified` |
| 3 | The decisions | the type is a deciding type |
| 4 | The note about web search | TDD and low-level TDD |
| 5 | The items of the parent | low-level TDD |
| 6 | The items that were routed to the parent | a plan |
| 7 | The coherence groups | there are groups |
| 8 | The questions of the builder or of the executor | the builder asked |

After the change:

- `_ReviewContext` holds what the parts read: the document, its content, the ancestors, the item
  graph, the sources, the groups, the gaps, the questions.
- Each part is a small class with one method: `async def text(context) -> str | None`. `None` means
  "not in this prompt".
- `_REVIEW_PARTS` is the list of the eight parts in the order of the table. `first_prompt` loads the
  context, asks each part for its text, and gives all of them to the size rule (`fit_first`) as
  today.
- The code that finds the slice of a narrow re-check (the changed blocks, the findings that landed)
  moves to its own method. It is not a prompt part: it decides which blocks the document shows.

The target: `run_review` goes from 262 lines to about 80, and no function in it is longer than about
50 lines.

Example: a new part "the open tickets of this component" is one class and one line in
`_REVIEW_PARTS`. Today it is an edit in the middle of a function of 146 lines.

### Part 4. One settings object for the runner

```python
@dataclass(frozen=True)
class RunnerSettings:
    web_lookups: bool = False
    source_refs: Mapping[str, str] = field(default_factory=dict)
    prompt_chars: int | None = DEFAULT_PROMPT_CHARS
    read_chars: int | None = DEFAULT_READ_CHARS
    limits: Mapping[str, Limits] = field(default_factory=dict)
    consistency_pass: bool = True
    rating_pass: bool = False
    explain_pass: bool = False
    completeness_pass: bool = False
    owner_brief_pass: bool = False
    research_skip: str = "ask"

DraftRunner(service, declaration, engine, sources=None, sweep=None,
            settings=RunnerSettings(), systems_text=None)
```

- The defaults are the defaults of today. The rating, explain, completeness and owner-brief passes
  stay off.
- The objects that the runner works with (service, declaration, engine, sources, sweep,
  `systems_text`) stay parameters. Only the switches and limits move.
- The old keyword parameters go away. The run classes inside the runner (`_ReviewRuns`,
  `_ReviseRuns` and the others) take the settings object and not four separate booleans.
- `serve.build_runner` makes the settings object from the configuration in one place.

Example: a test that writes `DraftRunner(s, d, e, limits=x)` today writes
`DraftRunner(s, d, e, settings=RunnerSettings(limits=x))`. About 100 of the 124 constructions change
in this way.

## The answers to the questions of the ticket

| Question | Answer |
|---|---|
| Who owns `_document`, `_ancestors`, `_new_revision`? | The two reads: `DocumentReads`. `_new_revision` reads no database: a function in `content.py`. |
| Where do the research methods go? | `ResearchService`. The core uses one function of its module. |
| How do Accept and Ratify share the amendment code? | They stay in the core. `_amendment` becomes a function in `content.py`. |
| What is the cost in tests? | Calls and constructions change; no assertion changes. Part 1 about 35 test calls, part 2 about 40, part 4 about 100 constructions, part 3 none. A test that patches a name in `authoring.service` (for example `renormalized` in the Ratify tests) patches it in the module where the code is after the move. |
| How to cut the long functions? | `run_review` with the table of parts (part 3). `run_revise` is not in this design. |
| The parameters of `DraftRunner`? | 17 become 7 (part 4). |
| The setters after construction? | They stay. Each one gives the core a function of a higher layer (`assistants`, `systems`), which the core must not import. `on_decisions_pending` is also a real cycle: the coordinator needs the runner, and the runner needs the service. `use_actions` moves to `RunRecords`. |

## Proof

1. **The present tests pass.** Only calls and constructions change in them. No assertion changes.
2. **The import rules.** The import-linter contract of MERIDIAN-197 gets the five new modules:
   `content`, `research`, `evidence`, `plan_review` and `runs` do not import `authoring/service.py`.
3. **Each service works alone.** One test for each of the four services makes it from
   `DocumentReads` and the store, with no `AuthoringService`, and runs its main path.
4. **The prompt does not change.** Before the change of part 3, a test records the full first
   prompt of a review for each document type, narrow and full, with and without sources. The same
   texts must come out after the change, character for character.
5. **A new prompt part is one entry.** A test adds a part to the table and finds its text in the
   prompt.
6. **The settings.** A test: `RunnerSettings()` has the defaults of today. A test of the source:
   the constructor of `DraftRunner` has no switch or limit as a parameter.
7. **No more queries.** The query tests of MERIDIAN-128 pass with no change of a limit.

## The build tickets and their order

| Ticket | Content | Starts from |
|---|---|---|
| A | Part 1: `content.py`, the reads, `ResearchService` | main after PR #176 |
| B | Part 2: `EvidenceService`, `PlanReviewService`, `RunRecords` | main after A |
| C | Part 3: the review prompt as a table | main now |
| D | Part 4: `RunnerSettings` | main now |

C and D do not depend on A and B, so they can start before PR #176 is merged. C and D both change
`assistants/review.py` in different places; the second one to merge takes the first one's change.

## Documents

ARCHITECTURE (the modules of `authoring`, the table of prompt parts, the settings object) and the
CHANGELOG in each PR. Patch versions of core, CLI and API.
