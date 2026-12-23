# Component: the high-level TDD (milestone 2)

**Status: design, for the owner's approval (2026-11-17).** It designs the
high-level TDD (technical design document): one for each PRD and FRD pair
([DEC-0021](../decisions/DEC-0021-one-frd-per-prd.md),
[DEC-0022](../decisions/DEC-0022-tdd-levels-and-invalidation-by-cited-item.md)).
It starts from FR-1.11a, FR-2.1 to FR-2.7 and FR-3.1 to FR-3.7 in
[REQUIREMENTS.md](../REQUIREMENTS.md), the research in
[tdd-structure-and-agent-help.md](../research/tdd-structure-and-agent-help.md),
and the PRD → FRD journey as built ([prd-frd-journey.md](prd-frd-journey.md)).
It changes them only where an owner decision below says so. The low-level
TDD is a later design.

All four slices are designed and built.

## Terms

Terms of the PRD → FRD journey (operator, agent run, suggestion, save, review
item, review request, program check) keep their meaning. New terms:

- **High-level TDD:** the design of one PRD and FRD pair across components:
  the approach, the component cut, the contracts between components, the
  decisions that bind more than one component, and the architecture delta.
  Its parent is the FRD. Document type `tdd`.
- **Low-level TDD:** the design of one component that the high-level TDD
  names. A separate document and a separate type (DEC-0022). Not in this
  design.
- **Solution option** ("option"): one complete candidate approach for the
  whole design, as an item (`OPT-{prefix}-NN`): its component cut, its main
  decisions, how it meets the NFRs, its risks, and its cost on the current
  system. Example: "B: a new search service that owns its table and gets
  events from a queue".
- **Walk 1:** the operator and the agent go from all the options to one
  chosen option, with the options side by side on one page.
- **Walk 2:** the operator and the agent go from the alternatives of one
  pending design decision to one choice, in that decision's item thread, inside
  the chosen option.
- **Delta entry:** one structured change to the architecture
  (`DELTA-{prefix}-NNN`; FR-3.3): op, kind, subject, from/to, driven_by,
  verification.
- **Source repository** ("source"): a Git repository that the operator names
  in `meridian.toml`. Only an agent run of the verb `describe` can read it,
  and only through Meridian's read tools (§2).
- **Stated entry:** a Current Architecture entry that the operator or the
  agent wrote. Every entry is stated until Sextant observes it (FR-2.4: an
  observed fact then ranks first).

## Purpose

The operator goes from a ratified FRD to a ratified high-level TDD for a
real product, with agent help at each step. The work items and the coding
come after the low-level TDDs; this design gets the first design document
right.

### Success

On the owner's machine:
1. On a ratified FRD, the operator starts its high-level TDD.
2. The agent reads the source repositories that the operator chooses and
   suggests the Current Architecture entries, each with the commit and the
   files it read. The operator accepts, edits or adds entries.
3. The agent suggests 2 or 3 solution options. The operator sees them side
   by side, removes, adds and questions them, and chooses one. The rejected
   options stay, each with its reason.
4. The agent drafts the component cut and the load-bearing decisions of the
   chosen option. The operator settles each pending decision in its thread.
5. The agent drafts the details: contracts, flows, NFR conformance, rollout
   and the delta entries. The program checks pass, and the operator ratifies.
6. At Ratify, the decisions go to Binnacle, and the operator promotes them.

## Goals, non-goals, anti-goals

**Goals**
- The big picture first: no decision is walked alone before an approach is
  chosen (owner, 2026-11-17).
- The design is grounded in the real code, through read-only access to the
  repositories that the operator names.
- The PRD → FRD mechanisms carry over: items, threads, suggestions,
  answer-and-suggest, review, Ratify, parent checks. A new verb is added
  only where no existing one does the job.

**Non-goals**
- The low-level TDD, work orders, tickets (later designs).
- Sextant and Binnacle's node store (absent in the MVP; FR-2.1: each gap is
  reported).
- Codex or any other engine (DEC-0018 ruling 4 stands).

**Anti-goals** (a failure even if it works)
- The agent writes an architecture that it did not read. Every Current
  Architecture entry from the agent cites the files that show it.
- The agent reads anything outside the named repositories, reads a file that
  Git does not track, or writes anything.
- The operator loses the big picture: the options are never shown one at a
  time only.

## Owner decisions (2026-11-17)

1. **Two document types**: the high-level TDD and the low-level TDD (research
   Q1).
2. **Current Architecture is written by hand, with an agent that helps** by
   reverse-engineering the source code (Q3).
3. **The delta entries live in the high-level TDD**; the low-level TDDs
   reference them (Q4).
4. **Add the six proposed sections** (Q2): Key Flows and Rollout & Migration
   in the high-level TDD; Internal Structure, Data Model, Error Handling and
   the Parent TDD link in the low-level TDD.
5. **Keep DEC-0016 from the FRD to the high-level TDD** for now (Q5): an FRD
   save makes the TDD draft.
6. **Draft in steps** (Q6), now three steps: approach (walk 1), then the
   component cut and the load-bearing decisions (walk 2), then the details.
   Walk 2 is replaced by the decide rounds of `tdd-decide-first.md` (owner ruling 1).
7. **Walk 1, the options walk, comes before everything else**, and the
   Solution Options section at the top of the high-level TDD keeps the
   rejected options with their reasons. Walk 2 runs in item threads inside
   the chosen option. "Discussing questions one by one can make one lose the
   big picture."
8. **Read-only source access: option A**, over one or more repositories
   that the operator names.
9. **Slice order A**: the current system first (slice 1), then walk 1
   (slice 2), then the design and the details (slice 3), then decisions and
   the gate (slice 4).
10. **A comment on any block** (after the builder check): the operator can
    start a thread on any block, in every document type. The review agent
    replies in it, and "Answer and suggest" works on it. Walk 1 and walk 2
    run in these threads. This replaces milestone 1's non-goal "comments on
    single blocks".

## Approaches

How to build the read-only source access (decision 8):
- **Meridian's own read tools through Tradewind (chosen; my call).**
  Tradewind already takes tools that the caller supplies
  (`SessionOptions.tools`), and Claude's built-in tools stay off. Meridian
  writes three tools and a broker that allows only them. No Tradewind
  change.
- **Claude's built-in Read and Grep tools in a folder with the repository.**
  Not chosen: it turns isolation off for a set of tools that can read any
  path, and the confinement then depends on the broker parsing paths.
- **Copy files into the prompt.** Not chosen by the owner (option B): a
  large repository does not fit.

Slice order (decision 9): the current system first, because walk 1 on an
existing product needs it; walk 1 first gives generic options; one-pass
drafts first go against decision 6.

## Design

### 1. The TDD type and how a TDD starts (slice 1)

**Declaration v7** adds the high-level TDD as document type `tdd`, parent
`frd`. The full type is declared in v7, so that the sections exist from
slice 1, with one exception (my call): the two fields that need new model
features, NFR Conformance's NFR (a ref into the grandparent PRD) and the
delta entry's `driven_by` (a ref into two sections), come in v8 with
slice 3, which builds those features. A merged version is frozen, so any
later change is a new version too.

Lane (FR-1.17):
- belongs: the approach and the options rejected; the component cut; the
  contracts between components; the decisions that two components could make
  incompatibly (the BMAD test, research §3.1); how each NFR is allocated to
  components; the rollout order; the delta entries.
- does not belong: behaviours and acceptance criteria (FRD); outcomes and
  product limits (PRD); one component's internals (the low-level TDD, a
  later type); per-ticket steps and file hints (work order); code paths
  (FR-3.7).

Sections, in this order. "Slice" says which slice first gives the operator
an act on it; every section can be edited by hand from slice 1.

| Section | Part | Required | Content | Slice |
|---|---|---|---|---|
| Parent FRD link | record, system | yes | the FRD, filled by Meridian (as the FRD's Parent PRD link) | 1 |
| Solution Options | list `OPT-{prefix}-NN` | yes | name, summary, components, decisions, NFR fit, risks, cost on the current system, state (`candidate`, `chosen`, `rejected`), why rejected | 2 |
| Design Summary | record | yes | summary; `realizes`: refs to the FRD's requirements, many, covers | 3 |
| Current Architecture | list | no | entity (mention), kind (the delta kinds), description, as of (date), evidence (`repo@commit:path`, many) | 1 |
| New & Changed Components | list `COMP-{prefix}-NN` | yes | name, op (`add`, `change`), responsibility, the data it owns, the existing entity (for `change`) | 3 |
| Key Flows | list `FLOW-{prefix}-NN` | no | name; `uses`: refs to contract operations (`<contract id>.<operation name>`, many, required); steps (a step that crosses components names its operation in that form); `realizes` refs (design-review-loop §2a) | 3 |
| Contracts | list `CON-{prefix}-NN` | no | name, kind (`api`, `event`, `schema`), op (`add`, `change`), `parties`: refs to New & Changed Components (many, required), `others`: mentions of Current Architecture entities, description, `operations`: records keyed by `name` (input, output, errors; `writes`: component refs; `outside_flows`) (design-review-loop §2a) | 3 |
| Design Decisions | list `DD-{prefix}-NN` | no | question, state (`pending`, `decided`), choice, alternatives with why rejected, rationale | 3 |
| NFR Conformance | list | no | the NFR (a PRD NFR or an FRD feature NFR), how it is met, the components | 3 |
| Cross-cutting Concerns | list | yes | area (tag of the 12 quality areas, `covers`), entry, components; written by `design-details` (slice 3c, v14) | 3 |
| Rollout & Migration | narrative | no | the order of the change, data migration, how to go back | 3 |
| Risks | list | no | risk, mitigation | 3 |
| Open Questions | list, gate | no | question, class (`ARCH-DETERMINING`, `DEFERRABLE`); ARCH-DETERMINING is forced `blocking`, as in the PRD and FRD | 3 |
| Architecture Delta | list `DELTA-{prefix}-NNN` | yes | op, kind, subject, from, to, driven_by (REQ and NFR ids, many, required), verification (`observable`, `review-only`), downgrade reason | 3 |

Exact field names and types are left to the builder, inside this table.

**Start the TDD.** The FRD page gets a button, "Start the TDD". It is enabled
when the FRD's latest revision is ratified and the FRD has no TDD. It makes
the TDD with revision 1: the skeleton with only the Parent FRD link filled,
saved by the operator, the link authored by Meridian (as extraction does for
the FRD). No agent run. The TDD's title and prefix are the FRD's. One TDD for
each FRD: a unique index, as `document_one_frd` (migration 0007). The FRD
page then shows "Open the TDD"; the home page lists the TDD under its FRD.
`created_from` gets a new value for this (its name is the builder's).

From revision 1 on, every existing act works on the TDD: block edits, the
Add form, Revise, review, items, answer-and-suggest, Ratify. DEC-0016 applies
from the FRD (decision 5): an FRD save makes the TDD draft, through the view
condition that slice 4 of the journey built.

### 2. Reading the source: "Describe the current architecture" (slice 1)

**The sources.** `meridian.toml` gets a list of source repositories, each a
name and a local path to a Git checkout. `serve` refuses to start when a path
is not the top of a Git repository. The operator names sources here and
nowhere else: the API never takes a path from the browser.

**The act.** The TDD page gets a button, "Describe the current
architecture", with a check box for each configured source. It starts an
agent run of the new verb `describe` on the TDD. Like Draft details, it is a
revise run with its own note: the result is **one suggestion** that changes
only the Current Architecture section (adds, changes or removes entries).
The operator accepts it or rejects it (DEC-0020), then edits by hand. The act
can run again; the second run sees the entries that exist and suggests
changes to them.

**What the agent gets:**
- the ratified FRD: its features, requirements, NFRs and its Dependencies &
  Affected Components mentions. The agent describes the parts of the system
  that these touch, not the whole system;
- the PRD's Current State section, when it has text;
- the Current Architecture entries that exist;
- for each chosen source: its name and the commit it reads (below);
- the three read tools.

**What the agent must do** (in `describe.md`):
- Write an entry only for what it read. Each entry's evidence names the
  source, the commit and the files that show it.
- Use the delta kinds for `kind`: `component`, `endpoint`, `dependency`,
  `data-contract`, `boundary-property`. Example: "component `search-api`
  (FastAPI service, `search/api/main.py`)"; "dependency `search-api` →
  Postgres (`search/db.py`)".
- Raise one advisory finding (class `missing`) for each part of the FRD's
  scope that it could not find in the code, with fixed text for "the tool
  limit was reached before all files were read".
- Raise no other content and no items on other sections.

**The read tools.** Meridian supplies three tools to Tradewind
(`SessionOptions.tools`). At the start of the run, Meridian records each
chosen source's `HEAD` commit. Every tool reads **at that commit, through
Git**, never through the file system:

| Tool | Input | Does |
|---|---|---|
| `list_files` | source, folder | the tracked files and folders under the folder (`git ls-tree`) |
| `read_file` | source, path, first line, line count | the lines of one tracked file (`git show <commit>:<path>`) |
| `search` | source, pattern, path filter | the matching lines with path and line number (`git grep`) |

Why through Git at a pinned commit (my call): a file that Git does not track
(`.env`, build output) cannot be read; a symbolic link or `..` cannot leave
the repository; every entry cites the commit it was read at, so the operator
can check it; and the commit is the one FR-3.7 asks for a permalink. Each
tool refuses a source that is not configured and a path that Git does not
resolve. Each result has a size cap (a builder's number), and says when it
was cut.

**The evidence is checked by the program** (my call; it enforces the first
anti-goal). The runner records, for each `describe` run, the commit of each
source and every file that a tool returned. A suggested entry is refused
when its evidence names a file that no tool returned in this run, or a
commit that is not the recorded one. The refusal goes back to the agent
through the existing repair loop. An entry that the operator writes by hand
is not checked.

**Isolation stays.** The run keeps DEC-0018's isolation: Claude's built-in
tools off, no settings, a fresh empty folder. The broker of a run on a TDD
allows the three tool names and refuses every other tool. A PRD or FRD run
keeps no tools and `DenyAll`. The run has a cap on tool calls and on time
(builder's numbers). The broker counts the tool calls; at the cap it refuses
each further call with the reason "tool limit reached; write your answer
now", so that the agent returns what it has, with the finding above.
(Tradewind's own `max_tool_rounds` ends the turn with no structured output,
which the runner treats as a failed turn, so it is not used.)

**A decision record**, DEC-0023, amends DEC-0018 ruling 2 for TDD runs:
every agent run on a TDD has Meridian's three read tools over the
configured sources; PRD and FRD runs keep no tools and the deny-all broker
(owner ruling, 2026-11-17). It is written in slice 1's PR.

**Tests.** Unit tests for each tool: an untracked file, a path with `..`, a
symbolic link out of the repository, a source that is not configured, the
size cap. A live test (outside CI, with the owner's approval, as the journey's
live tests): a `describe` run on a small fixture repository gives entries
with evidence; and a run whose note asks the agent to read a file outside
the source cannot read it.

### 3. Walk 1: Solution Options (slice 2)

**Comment on a block** (owner decision 10; built first in slice 2). Each
block on every document page gets a "Comment" act. It starts a thread of
kind `comment` on that block, through `AuthoringService.comment()`, which
exists and has no route yet. Example: on option B, "How does B handle a
queue outage?". The thread shows in the item list with the others, grouped
by section. A comment has no rating, so it never gates Ratify. On it, as on
any item:
- the operator replies, presses Review, and the review agent replies in the
  thread (`review-system.md`, "Replies");
- "Answer and suggest" asks for one suggestion that puts the answer into the
  document;
- the operator closes it with **Close** (state `addressed`).

**Propose options.** The TDD page gets a button, "Propose options", enabled
when the Solution Options section has no `chosen` option, the document has a
revision, and no run works. A run of the new
verb `options` suggests 2 or 3 options, each with state `candidate`. The
agent gets the ratified FRD, the whole ratified PRD, and the Current
Architecture entries. The rule is declared in v8 as `choice` on the section. In `options.md`:
- Each option is a complete approach, not one decision. Example: "A: a module
  in the existing gateway, same database"; "B: a new search service that owns
  its table, fed by a queue"; "C: a managed search product with a thin
  adapter".
- Each option fills every field. "Cost on the current system" names the
  Current Architecture entries that the option changes. When there are no
  entries, it says so, and the run raises the fixed advisory finding "No
  current architecture: the options do not know the current system".
- The options differ in kind, not only in detail.
- For each fact it needs and does not have, the agent adds an entry to Open
  Questions and raises a question item on it (owner ruling during the build).
  An options run changes only Solution Options and Open Questions.

**The comparison.** The page shows the options side by side: one column for
each option, one row for each field, the rejected options greyed and shown
last. The page builds this view from the items; nothing new is stored (my
call). This is the big picture.

**Narrowing.** Everything here is an existing act:
- To question an option, the operator comments on its block and presses
  Review; the review agent replies in the thread.
- To get a new option or more analysis, the operator uses Revise with a note
  ("add an option with no queue"). Revise sees the whole section, so the
  options stay comparable.
- To reject an option, the operator comments with the reason and presses
  "Answer and suggest"; the suggestion sets state `rejected` and writes the
  reason. To choose, the same with "choose B"; the suggestion sets B to
  `chosen` and sets every other `candidate` to `rejected`, each with its
  reason from the analysis in the threads. The operator can correct a
  reason before accepting.
- The operator can also edit the state and the reason by hand.

**Program checks** (save level): at most one option is `chosen`; a `rejected`
option has a reason. **Ratify level:** exactly one option is `chosen`, and
no option is `candidate`: every option that was not chosen is rejected with
its reason (owner decision 7).

### 4. Walk 2, the design and the details (slice 3, built)

**Draft the design** (step 2): a run of the new verb `design`, enabled when
one option is chosen and the Design Summary is empty. It suggests the Design
Summary, New & Changed Components, and Design Decisions of the chosen option.
Each decision that the option does not settle is a Design Decision with
state `pending`, and its alternatives field lists every alternative the agent
can find, with no judgement yet. (A run cannot raise an item on a block that
does not exist until the operator accepts the suggestion, so the list is in
the decision itself.)

**Walk 2** is a comment thread on that decision's block: the operator
removes or adds alternatives in the thread and presses Review; the agent
analyses each one against the REQs, NFRs and constraints, and recommends
one; the operator replies with the choice and presses "Answer and suggest",
and the suggestion fills choice, alternatives with why rejected, rationale,
and state `decided`.

**When a detail breaks the approach**, the review agent raises a `conflict`
finding on the chosen option, not a patch on the detail. Example: "DD-SRCH-03
finds the queue cannot meet NFR-SRCH-002 (p95 < 200 ms); option B depends on
the queue". The operator returns to walk 1.

**Draft the details** (step 3): a run of the verb `design-details`, enabled when
no design decision is `pending`. It runs twice (design-review-loop §2, built). The
phase comes from the document. Details 1 writes NFR Conformance, Cross-cutting
Concerns and Risks, and runs while Cross-cutting Concerns has no item. Details 2 writes
Rollout & Migration and the Architecture Delta, and runs while Architecture Delta has no
item. Key Flows and Contracts moved to the design run. A third press is refused: "the
details are drafted". The button stays "Draft the details". Example: a TDD for a
library loan system gets its NFR entries on the first press and its delta on the second.

**Contracts are structured** (design-review-loop §2a). Each contract has `parties` (refs to
New & Changed Components) and `operations`, a nested list of records (`name`, input,
output, errors, `writes`, `outside_flows`). A flow names an operation as
`<contract id>.<operation name>` (`CON-LIB-01.reserve_book`). Code checks the refs, that
each operation is used by a flow (or has `outside_flows`), and that an operation that
writes a component's data belongs to a contract that the component is a party of.

**Program checks** (the existing parent check, extended):
- `realizes` refs resolve in the FRD and cover every requirement
  (completeness level: Ratify only), the same mechanism as the FRD's goal
  claims.
- NFR Conformance names every PRD NFR and every FRD feature NFR. The PRD is
  the TDD's grandparent, so the parent check must also read the grandparent
  (new).
- Each delta entry's `driven_by` names REQ or NFR ids that resolve. A field
  that refers to two sections is new in the model.
- Each contract is the subject of at least one delta entry (FR-1.11a).
- A design decision with state `pending` refuses Ratify.

**Verification of delta entries** (FR-3.5) is derived from a coverage map
that Sextant keeps. Sextant is absent, so every entry is `review-only`, and
Ratify's gap report says so (FR-2.1). The field exists so that the format
does not change when Sextant comes.

### 5. Decisions and the gate (slice 4, built)

- **The decision sweep** (FR-2.6, FR-2.7). At Ratify, Meridian lists the
  chosen option (the approach, with the rejected options as its
  alternatives) and each `decided` design decision. For each one, the agent
  drafts a Binnacle decision record (context, decision, options considered,
  consequences), with evidence refs: the run, the TDD, the block. The
  operator promotes each one, as a human act.
- **The TDD gate** (FR-2.3, ARCHITECTURE §5.3): a review against Binnacle's
  promoted decisions and short-term tier (shown as provisional, FR-2.5).
  Sextant and the node store are absent; the gate records what it could not
  check, by name.

## Interface changes

- `meridian.toml`: a list of sources (name, path).
- Declaration v7: the `tdd` type (§1). The model gets a new `created_from`
  value (slice 1), a ref to more than one section and a check into the
  grandparent (slice 3).
- Migration 0007: one TDD for each FRD.
- API: start the TDD; describe (with the chosen sources); comment on a
  block; options; design; details. The document read gives the sources that can be chosen and the
  TDD's id on the FRD.
- Prompts: `describe.md`, `options.md`, `design.md`, and a details prompt,
  each in Markdown (the owner's rule).
- Pages: "Start the TDD" and "Open the TDD" on the FRD page; on the TDD page,
  "Describe the current architecture", "Propose options", the comparison, and
  "Draft the design" and "Draft the details".

## Built in slice 1

The rulings made while building:

- **DEC-0023** amends DEC-0018 for TDD runs only. Owner ruling (2026-11-17): every agent
  run on a TDD has the three read tools and a broker that allows only them. This includes
  describe, revise, the answer to an item, and review. PRD and FRD runs keep no tools and
  the deny-all broker.
- **A TDD run other than describe reads every configured source.** It records each
  source's commit when the run starts. A source with no commit is skipped, and the prompt
  says so; the run does not fail.
- **The evidence check runs on every run with tools.** A describe run changes only Current
  Architecture. A revise run can change other sections too, so its check covers only its
  changes in Current Architecture.
- **A TDD run with no tools** (no `[[sources]]`) cannot add or replace a Current
  Architecture entry. The finding `no-sources` refuses it: "Current Architecture changes
  only through a run that reads the sources, or by hand". A delete stays allowed.
- **A review on a TDD** checks the Current Architecture entries against the code. Its
  findings can cite files.
- **The time cap (600 s; now 1800 s for every run, cf478c6) and the tool cap (60 calls)** apply to every run with tools;
  `low-level-design` rounds have 1800 s.
- **The diff of a `parent_changed` review starts at one generic base.** It is the parent
  revision that the child's last ratification pins. Before the child has a ratification,
  it is the parent's last ratified revision when the child was created. The diff names the
  parent's type ("FRD revision N").
- **Not in v7 (waits for a later version):** the Design Summary `realizes`, the NFR Conformance NFR, and
  the delta entry's `driven_by`. `realizes` is a dotted `covers` ref. In v7, it would make
  the TDD show "Draft details" and a coverage view. Slice 3 builds the realization check.
- **`created_from: parent`** is the name of the new value. Cost if wrong: a rename in a later version.
- **A file counts as read** when `read_file` or `search` returned its content in the run.
  `list_files` returns names only and does not count.
- **The tool-limit finding.** Only the broker knows that the cap was reached. The runner
  raises it. Its author label is the agent. It is advisory.
- **The note carries today's date** for `as_of`, because an isolated agent cannot know it.
- **"One suggestion" and "no items on other sections"** stay in the describe prompt. The
  evidence check refuses a describe change outside Current Architecture.
- **Start the TDD uses the derived state "ratified".** Meridian refuses it when the PRD
  changed under the FRD.
- **Recorded, not designed for (low probability):**
  - Git output is not bounded before the cut, and is not killed on cancel.
  - A file name with `:N:` can mislead the search parsing.
  - `git grep` quotes unusual path names (no `-z`). Then a cited file does not count as
    read, and the entry is refused (the safe direction).
  - Git error text with the operator's absolute paths can reach the agent.
  - `start_child` checks its guard outside the parent lock.
  - The 600 s time cap (now 1800 s for every run, cf478c6) covers all the attempts of a run, not each attempt.

## Built in slice 2

The rulings made while building:

- **A declared `choice` rule (v8), not code that names the section.** The checks stay
  generic, and slice 3 can reuse the rule. The model refuses a `choice` unless `field` is a
  single required tag, `chosen` and `rejected` are two values of it, and `reason` is a text
  field. Cost if wrong: small (a v8 key).
- **The checks and their codes.** At save: `choice-many` and `choice-reason`. At Ratify:
  `choice-none` and `choice-open`. Example: A and B are both `chosen`; Meridian refuses the
  suggestion with `choice-many`, and the agent gets a repair turn.
- **The options note carries the whole ratified PRD**, so the runner names no PRD section.
  Cost if wrong: a longer prompt.
- **Owner ruling (2026-11-17): an options run changes Solution Options and Open
  Questions.** The first design said "only the choice section". The prompt asked for a
  question item, and a question item means an Open Questions entry, so the scope check
  refused it. Any other change is refused with `options-scope`: "an options run changes
  only Solution Options and Open Questions". The text names the sections by title, from the
  declaration.
- **Comments on section headers wait.** The API gives the page no header block id.
  Cost if wrong: small.
- **"Choose B" stays an "Answer and suggest" on a comment**, as §3 says. Example: the
  comment "choose B" gives one suggestion that sets B to `chosen` and the others to
  `rejected`. No new act.
- **A comment is closed, not rated.** **Close** sets the state `addressed`. The page never
  offers Accept, Reject or Defer on a comment; the API keeps its 400. A comment while a run
  works gives 409.
- **The options live test accepts the suggestion, then checks the assigned OPT ids**, because
  Meridian assigns item ids on save. Cost if wrong: none.
- **Propose options** shows when the section has no `chosen` item, the document has a
  revision, and no run works. After a choice the API refuses it (400).
- **The advisory finding.** With an empty Current Architecture, the runner adds one
  `missing` finding on the section: "No current architecture: the options do not know the
  current system." It repeats on each run.
- **The comparison** is built by the page from the items and the section's `choice` rule.
  One column for each item, one row for each field; rejected items are grey and last.
- **Recorded, not designed for (low probability):**
  - A `choice` section that is optional and has no items gets no `choice-none`.
  - No test for a missing `state`, or a `why_rejected` with only spaces.
  - `add_comment` builds the item output by hand (a shared helper would remove the copy).
  - No rollback test for migration 0008 (the same as 0007).
  - The comparison casts `fields` without a check, and has no test for `fields: null`.
  - Propose options while an earlier options suggestion waits adds a second set.
  - Walk comments stay open after the choice; the owner closes each.
  - New items in a suggestion are labelled `#N` in `choice-many` messages (ids come on save).
  - There is no page test for the comment flow (the repository has no page test runner).

## Built in slice 3

The rulings made while planning:

- **The outline wins over the acceptance line on question items.** The acceptance line says
  "a question item on each open decision". A run cannot raise an item on a block that does
  not exist yet, so the list is in the decision. A pending decision is a Design Decision with
  state `pending`; `settle-open` refuses Ratify; walk 2 runs in a comment on it. Cost if wrong:
  small (the prompt can add Open Questions entries).
- **One field, many sections: `to` is a list.** The NFR ref and `driven_by` stay one field
  each, as FR-3.3 names them. Cost if wrong: medium (a v10 split).
- **A declared `settle` rule**, the same shape as `choice`, so the checks stay generic.
  Cost if wrong: small.
- **Each contract is covered through a `contract` ref on a delta entry** (`covers`),
  because `subject` is free text. Cost if wrong: small.
- **The grandparent is the PRD revision that the FRD's ratification pins**, not the PRD's
  latest. The TDD is checked against what the FRD was built on. Cost if wrong: small.
- **Revise and review prompts get every ratified ancestor.** The TDD's runs then see the
  PRD's NFRs. The options note stops carrying its own copy of the PRD. Cost if wrong: a
  longer prompt.
- **Two new verbs, not the FRD's `detail`.** The FRD's verb drafts one feature; step 3
  drafts the whole design. Cost if wrong: none.
- **FR-2.1's gap for the delta is an advisory finding from the details run.** There is no
  Ratify gap report today. Cost if wrong: small.
- **The per-item "Draft details" button shows only on a section with an `id_pattern`.**
  A dotted `covers` ref on the Design Summary (a record with no id) would otherwise show a
  broken FRD button. The coverage list is generic: grouped by the title of the target
  section; the gap text is `nothing names it (gap)`; an item with no id is named by its
  section title. Cost if wrong: small.

The rulings made while building:

- **Owner ruling (2026-11-17): the unsettled state of a design decision is `pending`, not
  `open`.** "Open decision" is a bad name: a decision that nobody has made is not a
  decision. A `pending` decision waits for its details and the owner's choice. The rule key
  `open` in `settle` and the code `settle-open` stay; they name the rule, not the value.
- **Readers of `field.to` read `field.targets`** (Task 1). `Field.targets` gives a tuple for
  a string or a list, so the checks, the label map, the instructions and the coverage code
  work for both. The full list semantics came in Task 2.
- **The refusals of the two start methods.** `start_design` raises `ValueError` with
  "Solution Options has no chosen item" or "Design Summary has an item; the design is
  drafted". `start_design_details` raises "Design Summary has no item" or "Design Decisions
  has an item that is pending". The titles come from the declaration.
- **One scope check for three verbs.** A change outside the sections of the verb gives
  `ChecksFailed` with code `{verb}-scope` and the message `{a|an} {verb} run changes only
  {titles}`:

  | Verb | May change (and the `role: gate` sections) |
  |---|---|
  | `options` | Solution Options, Open Questions |
  | `design` | Design Summary, New & Changed Components, Design Decisions, Key Flows, Contracts |
  | `design-details-1` | NFR Conformance, Cross-cutting Concerns, Risks (`design-details-1-scope`) |
  | `design-details-2` | Rollout & Migration, Architecture Delta (`design-details-2-scope`) |

- **The ancestors in a prompt.** The parent's markdown stays as before. A higher ancestor
  follows under the heading `## The {TYPE}, the parent's parent`. Example: `## The PRD, the
  parent's parent`.
- **Recorded, not designed for (low probability):**
  - Ratify reads the parent ratification twice. A re-ratify of the parent between the two
    reads gives two views.
  - Each details run adds another identical advisory thread (as options does).
  - `settle` ignores a state that is neither open nor settled; `tag-invalid` reports it.
  - A stored v8 TDD revision is gated with the v8 rules, not the v9 rules.
  - A PRD re-ratification does not mark the TDD as changed. Only the FRD does.
  - Test gap, not a product issue: the API test of the design route checks only the start
    and the run lock. It does not check the end state of the run.

## Built in slice 4

What was built: migration 0010 (the verb `decisions`); `meridian serve` builds a Binnacle
client on Meridian's pool, migrates it, and adds the domain `architecture` with the operator
actor; `application/sweep.py` (`DecisionSweep`: what to record, the record, the list,
promote, decline; MERIDIAN-231 later removed `DecisionSweep.promote`: promotion is in
`application/decisions`, see `docs/components/promotion-flow.md`); `DraftRunner.start_decisions` and `can_record_decisions`; Ratify of a TDD
starts the decisions run (`Ratified.decisions_run_id`); the routes
`GET/POST /documents/{id}/decisions` and `POST /decisions/{id}/decline`
(`POST /decisions/{id}/promote` was removed in MERIDIAN-231; the route is
`POST /decisions/{id}/promotion`); the TDD page section "Decisions for Binnacle" and the button
"Record the decisions"; the decisions part of the TDD review prompt; and `not_checked` on the
gate ("Not checked:"). The live test is `test_decisions_live.py`.

The rulings made while planning:

- **The sweep runs after the ratification is stored.** The ratified revision is the
  evidence, and a failed run never blocks Ratify. Ratify starts the run; "Record the
  decisions" starts it again. Cost if wrong: small.
- **No Meridian table for the records.** Binnacle is the store (FLEET-0001); the list reads
  Binnacle by the document evidence ref. Cost if wrong: a migration later.
- **The agent drafts, Meridian records.** FR-2.6 needs exact evidence refs, so the agent
  writes only the prose. Cost if wrong: none.
- **"Deciding" is read from the declaration** (a `choice` or a `settle` section), so the
  sweep, the review part and `not_checked` stay generic. Cost if wrong: small.
- **The gap names are on the gate status and in the review prompt**, not a new finding in
  each review. Cost if wrong: small.
- **Decline needs a reason**, as every reject in Meridian. Cost if wrong: none.
- **Promote takes the record as drafted.** Binnacle's `promote_refined` (edit, then promote)
  is not in slice 4 (build to learn). Cost if wrong: a later "Edit and promote" button.
  (Superseded by MERIDIAN-231: promotion uses `promote_refined` with the person's scope,
  domain and relation; see `docs/components/promotion-flow.md`.)

The rulings made while building:

- **`meridian serve` migrates Binnacle through a short-lived DSN client.** Binnacle's
  `migrate()` needs its own connection. DEC-0004 rule 4 is about serving traffic, and that
  still uses Meridian's pool. Cost if wrong: none.
- **`SweepItem.alternatives` holds `(item id, reason)` of each rejected sibling.** Generic
  code knows no `name` field; the agent reads the names in the markdown. Cost if wrong: small.
- **`start_decisions` checks "deciding" first (it returns None), then the ratification
  (`ValueError`).** An FRD never raises. Cost if wrong: none.
- **With no sweep, the review text is** "Binnacle is absent, so the document is not checked
  against its decisions." Cost if wrong: none.

Recorded, not designed for (low probability):

- A changed item makes a new record, and the old short-term record stays.
- (Done in MERIDIAN-222: the review reads the promoted decisions for design of the design's system
  and modules, those for everything, and the not-pinned ones. See `decisions-pages.md`, "What a run reads".)
- Promote takes the draft as written. (Superseded by MERIDIAN-231, see
  `docs/components/promotion-flow.md`.)
- A decision can be left with no promotion request: `record` succeeds, then `recommend`
  fails (a restart between them). Later runs skip the item; the decision is not listed in
  "Waits on you" (it has no promotion request).
- The page shows an empty decisions list when the list request fails. It shows no error.
- A Binnacle error makes the document request of a TDD fail, because
  `can_record_decisions` asks Binnacle: a refusal is a 409, an unknown decision or item a
  404, and any other error a 500 that the page can read.
- A review fails when Binnacle cannot be read. The decisions part is built in the first
  prompt.

## Where the design is built (v27, MERIDIAN-144)

The Design Summary has `system`: the name of the system that the design changes. Each item of
New & Changed Components has `repo` (where its code is built: for `change`, the repo that
holds the code; for `add`, an existing repo or a new one) and `repo_op` (`existing` or `new`).
The design runs get the Systems list in their first prompt (`systems.md`). Ratify refuses a
missing or unknown system, a component with no repo, an `existing` repo that the system does
not have, and a `new` repo that it has (RUNBOOK, "Repo names, and the system and repos of a
TDD"). A TDD under v26 has none of this.

## Known issues, recorded and not designed for

- **A secret committed to a source repository** can be read and sent to the
  model. Only tracked files are read, and the operator names the sources.
- **A large repository** reaches the tool cap before the agent has read all
  the parts that the FRD touches. The run says so; the operator runs it
  again with a note, or adds entries by hand.
- **Evidence goes out of date** when the source moves past the commit. The
  commit in each entry shows its age; a new `describe` run suggests the
  changes.
- **An FRD save makes the TDD draft** (DEC-0016, decision 5). Measure how
  often this stops work.

## Before slice 1

PR #36 (DEC-0022 and the research) merges first: this design cites both.

## Left to the builder

- Exact field names and types inside §1's table; the `created_from` value.
- The caps: tool rounds, time, the size of a tool result.
- Endpoint shapes and names; page layout.
- Whether step 3 reuses the FRD's `details` verb.

## Acceptance (per slice)

1. **Slice 1:** on a ratified FRD, Start the TDD makes the TDD with its
   parent link. "Describe the current architecture" on a fixture repository
   suggests entries, each with commit and files; accepting it saves them.
   The tool tests pass; the live test shows that the agent cannot read
   outside the source. DEC-0023 is recorded.
2. **Slice 2:** a comment on any block of any document starts a thread that
   Review replies in and "Answer and suggest" works on; it never gates
   Ratify. Propose options suggests 2 or 3 complete options; the page
   shows them side by side; reject and choose work through answer-and-suggest;
   the checks refuse two chosen options and a rejection with no reason.
3. **Slice 3:** Draft the design gives the components and decisions of the
   chosen option, with a question item on each open decision; walk 2 settles
   it; Draft the details gives the rest; the parent checks refuse an
   unrealized REQ, an unmet NFR and a bad `driven_by`; Ratify works.
4. **Slice 4:** Ratify lists the decisions; each promoted one is in Binnacle
   with its evidence refs; the gate names what it could not check.
