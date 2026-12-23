# Component: evidence, routing and the split design round (design, 2026-11-25)

**Status: built (2026-11-26).** See "Built" at the end for the rulings made while building.
It completes low-level TDD slice 3 (`low-level-tdd.md`, "Slice 3") on the same branch, before any PR. It comes from the slice-3
trial drive on ImportRunner (`.superpowers/sdd/2026-11-25-low-level-tdd-slice-3/progress.md`)
and the owner's rulings of 2026-11-25 in this document.

## Why

The trial drive showed four problems:

1. **The TDD stated facts about existing code that were false.** CON-PRI-03 said "the agent
   writes item ids"; in the code (`build_first_draft`) the agent writes labels and Meridian
   numbers the ids. Three TDD reviews in drive 2 did not find it: no criterion asks whether a
   statement about the existing system is true. 4 of the 5 TDD findings of the drive were of
   this kind.
2. **A TDD defect found by a low-level run stays on the low-level TDD.** A round can raise an
   item only on its own document. The finding cannot be fixed there, the TDD keeps the wrong
   text, and each other low-level TDD that reads the same contract can find it again.
3. **The one design round was too large.** It wrote 16 decisions and the whole design in one
   suggestion (119,000 output tokens). It reached the 600 s cap once, failed its save checks
   once, and the review then found about 10 places where the design contradicts the TDD
   (wrong contract ids, missed REQs, invented values).
4. **A retry after a failed turn sends only the retry note with the reason, not the first
   prompt.** In run 7 the session had lost the first turn, so the agent had no TDD, no FRD and no owner text, and it wrote one wrong Open
   Question. The runner did not log why the turn failed.

Owner's goal (unchanged): a planner writes the implementation plan from a ratified
low-level TDD with no question. A low-level TDD built on a wrong TDD cannot meet it.

## Owner rulings (2026-11-25)

1. **Facts are checked when they are written, at both TDD levels,** and the review checks
   them too. The draft cites the evidence by location, so the review reads only the cited
   places.
2. **Code is not the only source:** docs, Binnacle records and relations, the Sextant model
   and call graphs, and later business logic in Binnacle. Evidence is source-neutral.
3. **A defect in the TDD is fixed in the TDD,** not left to the low-level TDD. Batched, not
   one stop per finding.
4. **A cite names the remote repository and a commit that exists on the remote,** not a local
   path or a config name: Meridian will run in the cloud, and a design can span many
   services.
5. **Meridian reads each source at `origin/<ref>` (default `main`), never the working copy.**
6. Approaches: evidence A (inline cites), routing A (the finding goes on the TDD item),
   split design A (one verb, two phases by content).

## 1. Evidence

### 1.1 What needs a cite

**Each statement about how the existing system works today** carries at least one cite: what
existing code does, what a doc says, what a Binnacle record decides, what the system model
shows. A new design choice needs none: nothing exists yet to cite.

Example of a statement inside a new contract that needs a cite (CON-PRI-03 of the drive):
"The agent writes labels; Meridian numbers the ids
[evidence: github.com/ianynchen/meridian@b1c9509:packages/meridian-core/src/meridian/domain/authoring/changes.py#L280-L334]."

### 1.2 The cite form

An inline marker in any text field: `[evidence: <cite>]`, one cite each, many markers
allowed. The forms:

| Source | Form | Example |
|---|---|---|
| Git (code, docs) | `<host>/<owner>/<repo>@<commit>:<path>[#L<a>[-L<b>]]` | `github.com/ianynchen/meridian@b1c9509:docs/components/document-storage.md#L40-L52` |
| Binnacle record | `binnacle:<source>:<id>` | `binnacle:meridian:DEC-0016` |
| Sextant (reserved) | `sextant:<model id>:<node id>` | refused until Sextant is connected |

`<host>/<owner>/<repo>` is the source's remote URL, normalized: no scheme, no `.git`, no
user or token, lower case host. The commit is the full or 7+ character hash that the run
read.

The `evidence` field of Current Architecture (today `source@commit:path`) takes the same Git
form. A stored entry in the old form stays readable; a new agent entry must use the new form.

### 1.3 Reading at `origin/<ref>` (owner rulings 4 and 5)

Today each tool already reads the Git object store at one commit (`git show <commit>:<path>`),
never the working tree; the commit is the local `HEAD`. It changes:

1. A source gets an optional `ref` (default `main`) in the config.
2. At the start of a run: `git fetch origin <ref>`, then `git rev-parse origin/<ref>` gives
   the commit; `git remote get-url origin` gives the remote, normalized for the cite.
3. The tools read at that commit, as today.
4. When the fetch fails (offline), the run uses the last fetched `origin/<ref>` and its prompt
   says so ("the source is as of the last fetch"). That commit is still on the remote.
5. A source with no `origin` remote, or no `origin/<ref>`, is skipped and named in the prompt,
   as a source with no commit is today.

This is the same model as a later remote fetch (an MCP server or the GitHub API): a remote
repository plus a ref. Only the transport changes, so no stored cite changes.

### 1.4 The checks

- **The save check** (every run with sources, both TDD levels): each `[evidence: ...]` marker
  in the run's changes parses; a Git cite names the remote and the commit of one of the run's
  sources, and a file the run read (today's `check_evidence` rule, on markers in any field); a
  Binnacle cite (`binnacle:<source>:<id>`, the record's global id) names a record that exists; a Sextant cite is refused. A failure is a repair
  turn, as today. **Only a new or changed marker is checked** (my call, builder check): a
  marker that the stored item already has, unchanged, is not checked again, so an answer run
  that rewrites an item does not have to read every cited file again.
- **The review**, new criterion `verified` for `tdd` and `low-level-tdd`: "For each statement
  about how the existing system works today: does it cite its evidence? Read each cited place.
  Does it say what the statement says? A statement with no cite, or a cite that does not
  match, is a finding. When two sources disagree, raise one finding with both cites; do not
  pick one." The review reads only the cited places for the check, and searches only for an
  uncited statement.
- **A cite to an older commit** (owner ruling, 2026-11-25). Example: a cite `@b1c9509` while
  `origin/main` is at `c3d4e5f`.
  1. The statement is checked at the **cited** commit: not true there is a finding.
  2. **The code** (no model) checks whether the cited place changed between the cited commit
     and the run's commit (the old side of `git diff -U0 --text <old> <new> -- <path>`:
     a hunk that touches the cited lines means changed, and the cited lines are carried to the
     new commit by the hunks; a whole-file cite compares the blob). `git log -L` is not used:
     it reads line numbers of the new file.
  3. The first review reads each cite once. A later review skips it only while it is verified,
     unchanged since that check, and the text of the block that holds it is the same. Unchanged: recorded as "still current at `c3d4e5f`". Changed: the review reads the new
     text; still true is recorded as "still true at `c3d4e5f`"; no longer true is a finding,
     "the evidence changed since the cite", with both cites.
  4. The results go in a **verification record** per piece of evidence, not in the document
     text, in a new table `evidence_check` (owner ruling, 2026-11-26: a table now, so no
     migration is needed later for the cross-document question "a push to main changed
     changes.py: which documents have evidence there?"). One row per evidence marker per
     review run: `id`, `document_id`, `revision_id` (the revision checked), `run_id` (the
     review run), `evidence` (the marker text), `kind` (`git`, `binnacle`, `sextant`),
     `remote`, `commit_cited`, `path`, `lines` (nullable), `record_id` (Binnacle, nullable),
     `commit_checked` (nullable), `result` (`current`, `verified`, `changed-true`, `finding`), `thread_id`
     (the finding's item, nullable), `block_hash` (the hash of the text of the block that holds
     the marker; migration 0017), `checked_at`. Indexes: (`document_id`, `checked_at`) for
     the page; (`remote`, `path`) for the cross-document question. The page shows a summary of
     the latest review run per document, for example "Evidence checked at c3d4e5f on
     2026-11-26: 3 verified, 14 current, 2 changed and still true, 1 finding". The cite text is never
     rewritten by the agent or the code (DEC-0020: agent text goes through a suggestion the
     owner accepts). The name is **evidence**, never "cites" (DEC-0022's cites are the refs
     into the parent).
  5. The read tools accept a second commit, limited to commits on the remote, so the run can
     read the cited commit.
- **The prompts** of the design-stream verbs (describe, options, design, design-details,
  low-level-design) say the rule of §1.1 and the form of §1.2, with one example from another
  domain.

## 2. Routing: a TDD defect goes to the TDD

- **General for every child and parent** (owner ruling A, 2026-11-25): the store column, the
  service, the gate rule and the page line work for any child document and its parent
  (low-level TDD -> TDD, TDD -> FRD, FRD -> PRD). In this slice only the low-level prompts
  (rounds and review) tell the agent to use it; the FRD and TDD prompts get it later, when a
  drive shows the need (a prompt change, not a code change).
- A finding may name a parent item: a new optional review-item field `parent_item` (for
  example `CON-PRI-03`), valid only on a document with a parent whose latest revision has
  that item.
- **The anchor** is (section id, item id) on the parent, as for every review item (item ids
  are assigned once and kept across edits; a moved block is re-anchored by item). If the
  parent item is deleted, the routed item falls back to its section header, keeps the old id
  in its text ("CON-PRI-03 (now removed)"), and stays open until settled. "The TDD page shows
  ..." below is display text only, not an anchor.
- Meridian raises such a finding **on the TDD**, anchored on that item, with the text, the
  class and the rating as given, author the agent, and a recorded origin: the low-level TDD
  that raised it (new nullable `origin_document_id` on the thread). The TDD page shows "From
  the low-level TDD of ImportRunner". Nothing is raised on the low-level TDD.
- **The gate:** a child's Ratify is refused while a `blocking` item that it raised on its
  parent is open: "The TDD has N open items from this document". An open `advisory` routed
  item does not hold the child (owner ruling 2026-11-27: advisory never refuses Ratify, §2a).
  The rounds go on (no stop).
- **The TDD fix:** the owner settles the item on the TDD (Answer and suggest, or an edit, as
  for any TDD item), and ratifies the TDD. A changed cited item makes the low-level TDD draft
  (DEC-0022), as today.
- **The parent check first (round 1):** the first low-level round reads each TDD item that the
  component takes up against its cited evidence (§1), and raises each mismatch with
  `parent_item` before it asks any question. Later decisions can still make a TDD item wrong
  (example: the shared counter made the parallel fallback impossible); those findings are
  routed the same way.
- **A TDD item with no cite** (owner ruling A, 2026-11-25): the parent check searches the
  sources itself and raises only a real mismatch. A missing cite is the TDD review's
  `verified` finding, not a routed item. (No TDD exists outside today's trial data.)
- The rounds and the review do not raise again a `parent_item` finding that is open on the
  TDD. They raise one that the owner rejected, deferred or overruled again only when the owner's
  reason no longer holds for the current text. (The prompt gets these items, each with its state
  and `state_reason`.)

### 2.1 The rating of a routed item, and Defer (owner rulings, 2026-11-26 and 2026-11-29)

- **A routed item keeps the review's rating** (owner ruling 2026-11-29, which replaces the
  ruling of 2026-11-26). The earlier rule made each routed item on a parent item that a child
  cites `blocking`, whatever the review said. In trial 7 almost every contract was cited, so
  almost every routed item became blocking, also when the review's own text said "the rating
  is advisory" (8de7f788, 833cc00a, 8e40d53b). Each one then cost a parent fix, a parent
  re-check and ratify, and a review of each sibling. The review already applies the blocking
  test ("would a builder build the wrong thing?"), so its rating stands.
- **A routed `blocking` item cannot be deferred, on any document.** It is answered (the
  parent fixed) or rejected with a reason. An advisory routed item can be deferred.

### 2.2 When the child is wrong, not the parent (owner ruling, 2026-11-27)

Trial 6 (ac35622f): a review routed a conflict to the TDD although the fix was in the child
(the low-level TDD added its own time-cap setting against the TDD). The owner rejected it on
the TDD, and the child's defect was then recorded nowhere.

- **The review decides which side is wrong.** A conflict where this document is wrong is a
  local finding, with the parent's words in `quote_other`. `parent_item` is only for a parent
  that is wrong or misses what the child needs (review-system.md; the same rule in
  low-level-design.md for a design phase).
- **Code keeps the finding when the owner says the parent is right.** A routed item records
  its place in the child (`anchor_meta`: `child_section`, `child_item`). The owner's
  "Reject: the parent is right, fix the child" (`reject_item(..., fix_in_child=True)`)
  rejects it on the parent and raises the same finding on the child as a blocking conflict at
  that place (its section when the item is gone). An item routed before this has no recorded
  place and is refused with a message; the owner then raises the finding by hand.

## 2a. Two ratings: `blocking` and `advisory` (owner ruling, 2026-11-26)

`major` is removed. Today `blocking` and `major` both refuse Ratify, and the difference was
only a choice of words.

**The test (one question):** "If this item stays as it is, would someone who builds from this
document build the wrong thing, or be unable to build it?"

| Rating | Answer | Effect |
|---|---|---|
| `blocking` | yes | Ratify is refused while it is open |
| `advisory` | no: the document is right to build from; the item makes it clearer or better | no effect on Ratify |

Examples: "CON-PRI-03 says ids, the code writes labels" (blocking); "two NFRs conflict"
(blocking); "a term is used before it is defined" (advisory).

- **Declaration v15:** `ratings` holds `blocking` and `advisory` only, with the test above as
  the meaning. The forced ratings stay. The prompts and the generated instructions say the
  test; every `major` in them goes.
- **Code:** each "blocking or major" becomes "blocking"; the gate text "N blocking or major
  items open" becomes "N blocking items open".
- **Data:** a migration changes each stored `major` thread to `blocking`, then drops `major`
  from the allowed values. Both refuse Ratify, so no gate state changes. (The owner's server
  holds no document with items today: the Import PRD was reset to its brief on 2026-11-26.)
- **DEC-0019** (deferral and reopen) gets an amendment: its "blocking or major" rules become
  "blocking".
- **Risk:** with no middle rating, a finding that was `major` can be rated `advisory`, and
  Ratify can pass with a real problem open. The test question is the guard; the next PRD and
  TDD drives check it.

## 3. The split design round

`low-level-design` keeps one verb and one button. The phase comes from the content:

| Phase | When | Writes | Scope check |
|---|---|---|---|
| Rounds | a question is open, or the calls are not kept (kept = the owner accepted the item "The agent's calls") | Design Decisions, Open Questions | as today (`low-level-round`) |
| Design 1 | the frontier is empty, the calls are kept, Design Summary has no item | the kept calls as decisions, Design Summary, Internal Structure, Data Model, Contracts (detail), Error Handling, Flows (v16, [low-level-flows](low-level-flows.md)) | these sections and the gate section |
| Design 2 | Design Summary has an item, Integration Scenarios has none | Integration Scenarios, NFR Conformance, Risks, Architecture Delta, and Design Decisions for a new choice | these sections and the gate section |
| — | Integration Scenarios has an item | refused: "the design is drafted" | |

The code chooses the phase from the document state; the model does not. The code also marks
the item "The agent's calls" (class `agent-calls`) when a round raises it, so the wording of
the item cannot change the phase. Only the owner closes that item, with **Accept**; a reply
alone does not keep the list, and the next round asks each call that the reply names. The
design phases ask nothing: code refuses every local item (see "Built"), and only an item
routed to the parent passes. When the design needs a choice that is not decided, a design
phase writes it as a `decided` Design Decision with its reason in `rationale`. Each design
phase makes exactly one suggestion and must fill its required sections (see "Built").
The prompt tells the run its phase. The high-level TDD `design` verb uses the same phases.
Design 2 reads the saved Design 1 text, so the
scenarios cover the saved contract details and error items, and the save check of
`covers` (slice 3) applies to its output. `covers_from` coverage is a Ratify gate check
(`ref-uncovered`), not a save check.

The button text stays "Draft the design"; the run status says "running a design round"
for each phase.

## 4. The retry after a failed turn

- When a turn gives no usable output (an engine failure, no structured output, a cut at
  max tokens), the next turn sends **the first prompt again**, with the reason before it:
  "Your last turn produced no usable output: <reason>. Here is the full input again." A
  repair turn (the output failed the checks) stays as it is: the session has the output.
- The runner logs each failed turn: run id, attempt, kind (no output, checks failed, time
  cap), and the reason or the finding codes.

## 5. Declaration and data

- v15 is not merged yet, so this slice changes `v15.yaml` itself (the freeze rule is for
  merged files): the criterion `verified` for `tdd` and `low-level-tdd`; the review-item
  field `parent_item`; the two ratings (§2a).
- Four migrations (yoyo, the `meridian` set, with rollback steps; DEC-0004 rule 5): `0014`
  (`major` threads to `blocking`, and `major` dropped from the allowed severities), `0015`
  (`thread.origin_document_id`, nullable, a document id), `0016` (the table `evidence_check`,
  §1.4), `0017` (`evidence_check.block_hash`).
- Config: `[[sources]] ref` (optional, default `main`).

## 6. Evals (by hand, not CI; cap 10 model runs)

A new low-level drive on ImportRunner from the same TDD, with sources at `origin/main`:
the rounds (with the parent check first), Design 1, Design 2, one review, and the planner
check (a fresh agent reads only the low-level TDD and lists its questions; target 0).
Record: TDD findings routed to the TDD, rounds, questions, calls, scenarios by kind, the
review findings by criterion (especially `fits` and `verified`), and the planner's questions.
Then one TDD review with `verified` on drive 2's TDD: does it find CON-PRI-03?

## Built (rulings made while building, 2026-11-26)

What was built is in `CHANGELOG.md` ([Unreleased]). These rulings changed the text above.

**Owner rules**

- Gates are checked by code. The model decides only when code cannot (example: whether a
  cited claim is true; the rating of a new non-routed finding). When unsure, ask the owner.
- Each cite is verified once (result `verified` in `evidence_check`). A later review skips a
  cite only while the place is unchanged since the latest `verified` or `changed-true` check
  of that cite, and the text of the block that holds the cite is the same; the first review
  reads every new cite. Example: "The agent writes labels [evidence: X]" is verified. An edit
  makes it "The agent writes labels and ids [evidence: X]". X is unchanged, but the next
  review reads X again, because the claim changed (final review I-5).

**Evidence**

- The change check uses the old side of `git diff -U0 --text` (§1.4 rule 2), not `git log -L`.
  "Unchanged" means unchanged since the commit of the latest `verified`/`changed-true` row,
  not since the cite's commit; else a `changed-true` cite is read again at every review.
- The Binnacle cite is `binnacle:<source>:<id>`, for example `binnacle:meridian:DEC-0016`.
  The code puts the record text in the review prompt for each listed Binnacle cite; no new
  tool.
- A cite that the code cannot check (no source with that remote, the commit is not on the
  remote, the file is missing at the commit, the Binnacle record is missing) is a **blocking**
  finding raised by the code. An unverifiable fact can make someone build the wrong thing.
- Migration 0016 allows the result values `current`, `verified`, `changed-true`, `finding`.
- Migration 0017 adds `evidence_check.block_hash` (nullable text): the hash of the text of the
  block that holds the marker. A verified row counts only for the same (cite, block hash). Old
  rows have none, so their cites are read once more.
- A cite with an open finding item (raised by the model or by the code) is not read again and
  gets no second item: its row links to the open item. When the item closes, the next review
  reads the cite again.
- The migration ids 0015 (routing) and 0016 (evidence) are only names. Both depend on 0014 and
  are independent, so their run order does not matter.

**Routing**

- (Removed 2026-11-29 with §2.1: a child's save no longer re-rates a routed item.)
- "(now removed)" is in the item's own text. The page line is "From the low-level TDD of
  <title>".

**Split design**

- The phase comes from the document state, read once per run with the first prompt. Rounds
  run while a question is open or the calls are not kept. "Kept" is the owner's **Accept** on
  the item "The agent's calls" (owner ruling, 2026-11-26, replaces "an owner reply, or the
  item closed"). A reply alone does not keep the list: the next round asks each call that the
  reply names. A close by the agent does not keep it either: a run cannot close the item
  (its `answered` entry is skipped or refused). Reject or Defer by the owner closes the item
  but does not keep the list; the next round raises the list again. Then design 1, then
  design 2. Design phases ask no question.
- The code marks the item: a round's question whose text starts with "The agent's calls"
  (after Markdown marks and a label such as "Q4.") gets the class `agent-calls`. A question
  whose first line names the agent's calls but does not start with them goes back to the
  model (`low-level-calls`). Accept is open to a question with an owner reply, and to this class without one (owner ruling B, 2026-11-26: the owner presses Accept on an answered question when the answer is final).
- `covers_from` coverage is a ratification-gate check (`ref-uncovered`), not a save check; the
  save-time ref check runs on phase 2. Ratify still blocks a missing scenario.

**Trial-drive fixes (rulings, 2026-11-26)**

- **Design phases ask nothing (structural rule).** In a design phase, code refuses every local
  item. Only an item with `parent_item` (a defect routed to the parent) passes. This is the
  smallest rule that meets "design phases ask nothing" by code: it needs no reading of the
  item text.
- **Each phase fills its sections.** Design 1 and design 2 must each make exactly one
  suggestion. After it, design 1 needs Design Summary, Internal Structure, Contract Details
  (one entry for each contract the component takes up) and Error Handling
  (`low-level-design-1-missing`), and Data Model when the declaration requires it. Design 2
  needs Integration Scenarios, Risks and Architecture Delta (`low-level-design-2-missing`).
  Internal Structure, Error Handling, Risks and Architecture Delta are always required:
  every component has a structure, failures, a risk and a change.
- **The conditional rule.** NFR Conformance is required only when a TDD `nfr-conformance`
  item names the component (same party match), and a non-empty `realizes` only when the TDD
  component has `realizes`. An unconditional rule forces false entries. Cost: a component
  with a real NFR that the TDD did not allocate gets none; the review can still raise it.
- **Accept closes an answered question (owner ruling B).** The owner can Accept a question
  that has an owner reply; Accept sets the state `accepted`. Only an owner Accept counts: an
  owner reply alone keeps the question open, and a run cannot close it. `_design_phase` counts
  a question as open until it is accepted, rejected, deferred, or answered by a run (the run's `answered` entry sets the state `answered`).
- **An accepted question needs a decided Design Decision.** Each run (both TDD levels) must
  write a `decided` Design Decision for every accepted question that has none; its
  `rationale` starts with the first 8 characters of the question's ref. A new one replaces
  the earlier one for that question (the prompt says so; code does not check it). The save
  check refuses a run that leaves one out. Items carry `owner_replied`.
- **The high-level TDD rounds end by code.** The `design` verb uses the same phases as the
  low level (rounds, then design): rounds while a question is open or the owner has not
  accepted the calls item; the design phase after, with one suggestion. Rounds write only
  Design Decisions and Open Questions (`design-round-scope`); the design run writes Design
  Summary and New & Changed Components (`design-missing`) and asks nothing (`design-scope`).
  The mechanism is `_design_phase`, `calls_item` and `scope_findings`; none is new.
- **An unparseable cite is a blocking code finding.** An old-form cite
  (`meridian@<commit>:<path>`) or any `[evidence: ...]` text that does not parse gets a
  blocking `evidence-form` finding, once for each cite, with the same no-duplicate rule as the
  other code findings.
- **A low-level TDD has its own id prefix (owner ruling A).** Code sets it at creation to the
  parent prefix plus the component number (`COMP-PRI-04` gives `PRI4`), so `DD-PRI4-02` and
  `CD-PRI4-01` never repeat the TDD's ids or another component's. References into the parent
  keep the parent's ids.
- **A question stays in its component's lane (owner ruling).** At save, code refuses a
  low-level round question that names another component id (`COMP-...`) as its source
  (`low-level-round-lane`). The source is the clause that opens with "from" (after "(" or at
  the start of a sentence). A routed item (`parent_item`) and the calls list are not checked. Relevance test in
  the prompt: ask only if the answer changes what this component builds; for another
  component's part, ask the contract value (example: a time limit), not its internals.
- **A chosen option settles the options question (controller ruling).** For the TDD `design`
  verb, once Solution Options has exactly one chosen option, a question item on that section
  (its header or an option) is settled: code does not count it as open for the phase, and does
  not ask a Design Decision for it when the owner accepts it. Example: the options run asks
  "A or B?"; the owner chooses B by a comment and accepts the calls list; the next press is the
  design, not one more round. With no chosen option, `design` is refused as before.
- **A choice left to a low-level design names its owner.** The TDD prompt (`design.md`) and the
  TDD review criterion require that such a choice names the component that owns it; the
  review raises a finding when it does not.

**Retry**

- A retry after a lost turn sends the first prompt again, with the reason; the runner logs
  each failed turn at WARNING. A retry after a repair turn does not send the repair findings
  again.

## Known issues, recorded and not designed for

- A statement about today that has no cite is found by the review, not by the save
  check: only the model can tell such a statement from a design choice. The claim list
  (design-review-loop §6) now makes the review list each such statement. Code checks the
  quote of each claim and attaches the cite of a true one. A false one is a blocking
  finding. A statement that the model leaves out of the list stays unseen, and an item
  with a gap in a required cite always has an entry (`claim-missing`). Example: "the
  loan service already sends a mail on each late return" with no cite is a claim; the
  review reads the code and marks it true (code adds the cite) or false (a blocking finding).
- A cite proves a place was read; only the review checks that it says the same.
- A trial drive that needs unmerged code must push a branch and set `ref` on the source.
- Stored Current Architecture entries in the old `source@commit:path` form are not rewritten.
- A cite that was found true, then a finding, then reverted to the same text is skipped: the
  check ignores a later finding row (low probability).
- Migration 0016 was edited in place while unmerged. A database that applied the old 0016
  must be reset (check the trial database first).
- A bad routed item raises before the local findings are collected (one extra repair turn); a
  routed write does not lock the parent; Ratify re-check reads only child threads.
- The first-message lookup can tie on `created_at`.
- A test gap: no test pins the wording of the retry prompt.
- A normal question whose first line names "the agent's calls" goes back to the model once
  (`low-level-calls`), even when it is not the list (low probability).
- Each design-stream run fetches its sources at its start, inside the HTTP request of the
  button, one after the other (up to 30 s each). A slow remote delays the answer, and a
  `RunInProgress` refusal comes only after the fetch (final review M-3).
- The retry sentence in the prompts reads as one long sentence.
- `scripts/check.sh` uses the fixed container name `meridian-check-pg`; two parallel runs
  clash.
- A bare old-form cite (`<repo>@<commit>:<path>` with no `[evidence:` wrapper) is not
  detected: the pattern matches email-like text too often.
- Design 2 cannot raise a local defect of design 1 (every local item is refused). Scenario:
  design 1 wrote two rules that conflict. The review run catches it, not design 2.
- A short component name can match a longer party name in the NFR Conformance rule.
  Scenario: component "Api" matches the party "Api gateway", so NFR Conformance is required
  for it.
- A question source written without the word "from" is not caught by the lane check.
  Scenario: "(Per COMP-PRI-03: which library?)" passes.
- The owner presses Accept on a question before accepting the round's suggestion that holds
  its decision. A waiting suggestion does not count, so the next run lists the question again
  under "Accepted questions with no Design Decision" and must write a Design Decision for it
  in its own suggestion (else it is refused, `design-decision-missing`). The owner who accepts
  both suggestions gets two Design Decisions for one question. Accept the round's suggestion
  first.
- A parent prefix of more than 6 characters, plus the component number, fails at Start (clear
  error). Parent `PRI` with component 12 and parent `PRI1` with component 2 both give `PRI12`;
  ids are per document, so nothing breaks.
- The recorded check does not run in design 2. The rule "replace, not duplicate" for a
  round's Design Decision is prompt-only, and long question bodies lengthen the ref list.

## Left to the builder

- The exact regex of the marker and of the normalized remote.
- Where the fetch runs (once per run, or cached per source for a short time).
- The text of the TDD page line for a routed item.
