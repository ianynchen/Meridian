# Component: evidence, routing and the split design round (design, 2026-11-25)

**Status: approved by the owner (2026-11-26).** It completes low-level TDD slice 3
(`low-level-tdd.md`, "Slice 3") on the same branch, before any PR. It comes from the slice-3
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
| Binnacle record | `binnacle:<record id>` | `binnacle:DEC-0016` |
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
  Binnacle cite names a record that exists; a Sextant cite is refused. A failure is a repair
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
     and the run's commit (`git log -L <a>,<b>:<path> <old>..<new>`, which follows moved
     lines; a whole-file cite compares the file).
  3. Unchanged: recorded as "still current at `c3d4e5f`". Changed: the review reads the new
     text; still true is recorded as "still true at `c3d4e5f`"; no longer true is a finding,
     "the evidence changed since the cite", with both cites.
  4. The results go in a **verification record** per piece of evidence, not in the document
     text, in a new table `evidence_check` (owner ruling, 2026-11-26: a table now, so no
     migration is needed later for the cross-document question "a push to main changed
     changes.py: which documents have evidence there?"). One row per evidence marker per
     review run: `id`, `document_id`, `revision_id` (the revision checked), `run_id` (the
     review run), `evidence` (the marker text), `kind` (`git`, `binnacle`, `sextant`),
     `remote`, `commit_cited`, `path`, `lines` (nullable), `record_id` (Binnacle, nullable),
     `commit_checked` (nullable), `result` (`current`, `changed-true`, `finding`), `thread_id`
     (the finding's item, nullable), `checked_at`. Indexes: (`document_id`, `checked_at`) for
     the page; (`remote`, `path`) for the cross-document question. The page shows a summary of
     the latest review run per document, for example "Evidence checked at c3d4e5f on
     2026-11-26: 14 current, 2 changed and still true, 1 finding". The cite text is never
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
- **The gate:** a child's Ratify is refused while an item that it raised on its parent is
  open: "The TDD has N open items from this document". The rounds go on (no stop).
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
  TDD (the prompt gets the open items on the TDD that this document raised).

### 2.1 The rating of a routed item, and Defer (owner rulings, 2026-11-26)

- **The code sets the rating:** a routed item on a parent item that a child cites
  (DEC-0022 cites) is `blocking`. The agent's rating is not used for it. A routed item on an
  item that no child cites keeps the agent's rating and the parent's normal rules.
- **A routed `blocking` item cannot be deferred, on any document.** It is answered (the
  parent fixed) or rejected with a reason. An advisory routed item can be deferred.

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
| Rounds | a question or the calls list is open, or not raised yet | Design Decisions, Open Questions | as today (`low-level-round`) |
| Design 1 | the frontier is empty, the calls are kept, Design Summary has no item | the kept calls as decisions, Design Summary, Internal Structure, Data Model, Contracts (detail), Error Handling | these sections and the gate section |
| Design 2 | Design Summary has an item, Integration Scenarios has none | Integration Scenarios, NFR Conformance, Risks, Architecture Delta | these sections and the gate section |
| — | Integration Scenarios has an item | refused: "the design is drafted" | |

The prompt tells the run its phase. Design 2 reads the saved Design 1 text, so the
scenarios cover the saved contract details and error items, and the save check of
`covers_from` and `covers` (slice 3) applies to its output.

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
- Migration (yoyo, the `meridian` set, `0014-…`, with rollback steps; DEC-0004 rule 5):
  `thread.origin_document_id` (nullable, a document id); `major` threads to `blocking`, and
  `major` dropped from the allowed severities; the table `evidence_check` (§1.4).
- Config: `[[sources]] ref` (optional, default `main`).

## 6. Evals (by hand, not CI; cap 10 model runs)

A new low-level drive on ImportRunner from the same TDD, with sources at `origin/main`:
the rounds (with the parent check first), Design 1, Design 2, one review, and the planner
check (a fresh agent reads only the low-level TDD and lists its questions; target 0).
Record: TDD findings routed to the TDD, rounds, questions, calls, scenarios by kind, the
review findings by criterion (especially `fits` and `verified`), and the planner's questions.
Then one TDD review with `verified` on drive 2's TDD: does it find CON-PRI-03?

## Known issues, recorded and not designed for

- A statement about today that has no cite is found only by the review, not by the save
  check: only the model can tell such a statement from a design choice.
- A cite proves a place was read; only the review checks that it says the same.
- A trial drive that needs unmerged code must push a branch and set `ref` on the source.
- Stored Current Architecture entries in the old `source@commit:path` form are not rewritten.

## Left to the builder

- The exact regex of the marker and of the normalized remote.
- Where the fetch runs (once per run, or cached per source for a short time).
- The text of the TDD page line for a routed item.
