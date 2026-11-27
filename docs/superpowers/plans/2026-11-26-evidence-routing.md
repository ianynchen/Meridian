# Evidence, Routing, Two Ratings and the Split Design Round Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Statements about today cite their evidence (checked at save and by the review, with
a record table), a child's finding on its parent goes to the parent, ratings are `blocking`
or `advisory`, the low-level design is written in two phases, and a retry after a lost turn
resends the input.

**Architecture:** Declaration v15 (unmerged, edited in place) gets two ratings, the criterion
`verified` and the review-item field `parent_item`. Three yoyo migrations (0014 ratings, 0015
routing, 0016 `evidence_check`). The sources are read at `origin/<ref>`. The evidence check
extends `sources.check_evidence`; routing lives in the authoring service; the split design
extends the slice-3 round path in `runner.py`.

**Tech Stack:** Python 3.13, pydantic, psycopg, yoyo, pytest; FastAPI; Next.js.

**Spec:** `docs/components/design-evidence.md` (approved 2026-11-26). Background:
`docs/components/low-level-tdd.md` "Slice 3".

## Global Constraints

- Ratings are `blocking` and `advisory` only. The test (verbatim in the declaration meaning
  and the prompts): "If this item stays as it is, would someone who builds from this document
  build the wrong thing, or be unable to build it?"
- Evidence marker: `[evidence: <cite>]`. Git cite: `<host>/<owner>/<repo>@<commit>:<path>[#L<a>[-L<b>]]`
  (host lower case, no scheme, no `.git`, no user/token); Binnacle `binnacle:<record id>`;
  Sextant `sextant:<model id>:<node id>` is refused.
- Sources are read at `origin/<ref>` (default `main`), never the working tree or local `HEAD`.
- A routed item on a parent item that a child cites is `blocking`, set by code, and a routed
  `blocking` item cannot be deferred on any document.
- The name is "evidence", never "cites" (DEC-0022's cites are refs into the parent).
- Every prompt `.md` keeps its frontmatter; `hash:` matches the body; ASD-STE100 style; no
  guard-list word; examples from another domain than the PRD-import fixture.
- Migrations: yoyo, the `meridian` set, each with rollback steps (DEC-0004 rule 5).
- Tests: never use the `meridian-test-pg` container or any existing container; run the gate as
  `env -u MERIDIAN_TEST_DSN scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files`.
- Live model runs stay out of CI and `scripts/check.sh`.

## Review Focus

1. A source with no `origin` remote, or no `origin/main`, is skipped and named in the prompt; a
   fetch that fails uses the last fetched `origin/main` and the prompt says so (Task 2).
2. An answer run that rewrites an item and keeps its old evidence marker unchanged saves even
   when the run did not read that file (Task 3).
3. A routed item whose parent item is deleted later falls back to the section header with
   "(now removed)" and stays open (Task 5).
4. Defer of a routed `blocking` item on a `tdd` is refused; an advisory routed item defers
   (Task 5).
5. "Draft the design" after Integration Scenarios has an item is refused, and the API flag is
   false; with Design Summary only, it runs phase 2 (Task 6).

---

### Task 1: Two ratings

**Files:** `packages/meridian-core/src/meridian/domain/docmodel/v15.yaml` (`ratings`, forced
ratings, any criterion text naming `major`); every source file that names `major` (grep
`"major"` and `major` in `packages/meridian-core/src`, `apps/*/src`, prompts); new
`packages/meridian-core/src/meridian/adapters/store/migrations/0014-two-ratings.py`;
`docs/decisions/DEC-0019-*.md` (amendment); tests that assert `major`.

**Interfaces:** Produces: severities `blocking` | `advisory`; gate reason "N blocking items
open" (replaces "N blocking or major items open").

- [ ] **Step 1:** Failing tests: v15 `ratings` keys == `["blocking", "advisory"]` and the
  blocking meaning contains the test question; a review item rated `major` under v15 is
  refused at raise (`review-rating-unknown`); the gate reason text "2 blocking items open";
  migration test (existing migration-test style): a `major` thread becomes `blocking`, and an
  insert of `major` after 0014 fails the CHECK; rollback restores the old CHECK.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement: v15, code, prompts (`hash:` updated),
  migration 0014 (`UPDATE thread SET severity='blocking' WHERE severity='major'`, then the CHECK
  `severity IN ('blocking','advisory')`), DEC-0019 amendment, CHANGELOG line.
- [ ] **Step 4:** Gate — PASS. **Step 5:** Commit `feat: two ratings, blocking and advisory`.

### Task 2: Sources read at `origin/<ref>`

**Files:** `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`[[sources]] ref`),
`apps/meridian-cli/src/meridian/adapters/cli/serve.py`,
`packages/meridian-core/src/meridian/application/assistants/sources.py`,
`packages/meridian-core/src/meridian/application/assistants/runner.py` (`_sources_for`),
the sources prompt part (`prompts/sources*.md`); tests beside the existing sources and config
tests; `docs/RUNBOOK.md`.

**Interfaces:**
- Produces: `MeridianConfig.source_refs: dict[str, str]` (default `"main"` per source);
  `DraftRunner(..., source_refs=...)`.
- Produces in sources.py: `async def remote_commit(path: Path, ref: str) -> tuple[str, str, bool]`
  returning (normalized remote, commit of `origin/<ref>`, fetched: bool); runs
  `git fetch origin <ref>` (failure → `fetched=False`, use the existing `origin/<ref>`),
  `git rev-parse --verify origin/<ref>`, `git remote get-url origin`. Raises `ValueError` when
  there is no `origin` or no `origin/<ref>`.
- Produces: `def normalize_remote(url: str) -> str` (examples:
  `https://github.com/IanYnChen/Meridian.git` → `github.com/ianynchen/meridian`;
  `git@github.com:ianynchen/meridian.git` → same; a token or user in the URL is dropped).
- `SourceReads` keeps its shape; each source also carries its normalized remote (for Task 3).
- The sources prompt part names each source by its remote and commit, and says "as of the last
  fetch" when `fetched` is False.

- [ ] **Step 1:** Failing tests: `normalize_remote` table (the 3 examples above, plus
  `ssh://git@github.com/a/b` → `github.com/a/b`); `remote_commit` on a temp repo with a bare
  `origin` (commit pushed to origin/main, a newer local unpushed commit → returns the origin
  commit); fetch failure (origin path removed after the first fetch) → `fetched` False and the
  last commit; no origin → `ValueError`; config: `ref` defaults to `main`, a non-string `ref` is
  a `ConfigError`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Gate — PASS.
- [ ] **Step 5:** Commit `feat: sources are read at origin/<ref>`.

### Task 3: Evidence markers and the save check

**Files:** `sources.py` (`check_evidence` and a new marker parser), `runner.py` (call the check
on every design-stream run with sources: describe, options, design, design-details,
low-level-design, answer runs on these types), the prompts of those verbs (one rule and one
example each, `hash:` updated); the Current Architecture `evidence` field values take the new
Git form; tests beside the existing evidence tests.

**Interfaces:**
- Produces: `def parse_evidence(text: str) -> list[Evidence]` with
  `@dataclass(frozen=True) class Evidence: raw: str; kind: Literal["git","binnacle","sextant"];
  remote: str | None; commit: str | None; path: str | None; lines: tuple[int, int] | None;
  record_id: str | None`.
- Produces: `check_evidence(changes, reads, section, *, stored: Mapping[str, set[str]], binnacle_ids: Callable[[str], Awaitable[bool]] | None)` —
  checks every marker in any text field of each change that is **new or changed** against
  `stored` (the item's markers in the latest revision, by item id); finding codes:
  `evidence-unread` (as today), `evidence-form` (does not parse), `evidence-unknown-record`
  (Binnacle id not found), `evidence-sextant` (refused). The describe-only `describe-scope`
  behaviour stays for describe runs.
- An old-form `source@commit:path` value already stored is not checked again (it is unchanged).

- [ ] **Step 1:** Failing tests: parse table (git with/without lines, binnacle, sextant, bad
  form); a change with a marker to an unread file → `evidence-unread`; the same marker already
  stored unchanged → no finding (Review Focus 2); a marker to a commit not of the run →
  `evidence-unread`; sextant → `evidence-sextant`; binnacle id missing →
  `evidence-unknown-record`; a design run's change with a bad marker gets a repair turn.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Gate — PASS.
- [ ] **Step 5:** Commit `feat: evidence markers checked at save`.

### Task 4: The `verified` review and the `evidence_check` table

**Files:** new migration `0016-evidence-check.py` (table and indexes, spec §1.4); the store port
and adapter (insert rows, read the latest run's rows for a document); `sources.py` (a code-only
check of whether a cited range changed: `git log -L <a>,<b>:<path> <cited>..<run commit>`, a
whole file compares the blob); the read tools accept an optional `commit` limited to commits on
the remote; `runner.py` review path for `tdd` and `low-level-tdd`; v15 criterion `verified`
(both types, text verbatim from spec §1.4); review prompt part listing the changed evidence;
API document read gets `evidence_summary: {commit, checked_at, current, changed_true, findings} | null`;
the page shows the summary line; regenerate `openapi.json` and `api.d.ts`.

**Interfaces:**
- Produces: `async def evidence_changed(path: Path, cited: Evidence, run_commit: str) -> bool`.
- Produces store: `insert_evidence_checks(rows)`, `latest_evidence_checks(document_id)`.
- The review run: for each marker in the latest revision, the code decides `current` (unchanged);
  the changed ones go to the prompt; the review answers per changed marker `changed-true` or a
  finding (`verified`); one row per marker is written with the run id.

- [ ] **Step 1:** Failing tests: migration up/down; `evidence_changed` on a temp repo (range
  untouched → False; edited line in range → True; lines moved by an insert above → False);
  a review with 2 markers (1 unchanged, 1 changed) writes 2 rows (`current`, and the model's
  answer from the fake engine); the summary in the API read; the criterion text in v15.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Gate — PASS.
- [ ] **Step 5:** Commit `feat: the verified review and the evidence record`.

### Task 5: Routing a finding to the parent

**Files:** `domain/docmodel/content.py` (`ReviewItem.parent_item: str | None`), v15 review-item
schema; new migration `0015-routing.py` (`thread.origin_document_id uuid NULL REFERENCES
document(id)`); the authoring service (raise on the parent; the child gate; the rating rule;
Defer refusal; the deleted-item fallback); `runner.py` (low-level rounds and review: open routed
items given to the prompt); `prompts/low-level-design.md` and the review prompt for low-level
(the parent check first in round 1, `parent_item`); API `ItemOut.origin` (title of the origin
document, nullable) and the page line "From the low-level TDD of <title>"; regenerate the client.

**Interfaces:**
- Produces: a review item with `parent_item` on a document with a parent is stored on the
  parent, anchored on (section of that item, item id), `origin_document_id` = the child; its
  severity is `blocking` when any child of the parent cites that item, else the given rating.
- Produces gate reason on the child: "The <PARENT TYPE> has N open items from this document".
- `can_defer(doc_type, severity, routed: bool)`: False for `blocking` when routed, and as
  today for `low-level-tdd`.

- [ ] **Step 1:** Failing tests: a low-level round's finding with `parent_item: CON-ACME-01`
  lands on the TDD with origin set and rating `blocking` (cited), and nothing on the child;
  the child's gate shows the reason and Ratify refuses; the TDD item answered → the child's
  reason goes; an uncited parent item keeps the given rating; Defer of the routed blocking item
  on the TDD → `ValueError`; advisory routed → defers; the parent item deleted → the thread
  re-anchors on the section header and its text keeps "CON-ACME-01 (now removed)" (Review
  Focus 3); `parent_item` on a PRD (no parent) → refused at raise; the general case: an FRD
  finding with `parent_item` lands on the PRD.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Gate — PASS.
- [ ] **Step 5:** Commit `feat: a child's finding on its parent goes to the parent`.

### Task 6: The split design round

**Files:** `runner.py` (`_VERB_SECTIONS` phase keys, the phase from content, the refusal,
the scope check per phase), `apps/meridian-api/.../documents.py` (`can_low_level_design` false
once Integration Scenarios has an item), `prompts/low-level-design.md` (the phase rules),
tests in `test_low_level_design_runner.py` and the API test.

**Interfaces:**
- Produces: `_VERB_SECTIONS["low-level-design-1"] = ("design-decisions", "design-summary",
  "internal-structure", "data-model", "contract-details", "error-handling")`,
  `_VERB_SECTIONS["low-level-design-2"] = ("integration-scenarios", "nfr-conformance", "risks",
  "architecture-delta")`. Phase: rounds while a question is open or the calls list is not kept;
  phase 1 when Design Summary is empty; phase 2 when Design Summary has an item and Integration
  Scenarios has none; refused after ("Integration Scenarios has an item; the design is drafted").
- The note tells the run its phase (the runner appends one line: "Phase: design 1" or "design 2").

- [ ] **Step 1:** Failing tests: phase-1 output that writes Integration Scenarios →
  `low-level-design-1-scope`; phase-1 output with summary + units → succeeds; phase 2 with
  scenarios → succeeds; phase-2 output changing Internal Structure → scope finding; start after
  scenarios exist → `ValueError`; API flag false then (Review Focus 5); a round that asks still
  uses `low-level-round` scope.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Gate — PASS.
- [ ] **Step 5:** Commit `feat: the low-level design in two phases`.

### Task 7: The retry resends the input; failed turns are logged

**Files:** `runner.py` (`_attempts`), the retry prompts (`*-retry.md`, wording "Here is the full
input again."), tests beside the existing attempt tests.

**Interfaces:** Produces: after a turn with no usable output (not ok, or no structured output),
the next prompt is `verb.retry(reason) + "\n\n" + first_prompt`; a repair turn (checks failed)
is unchanged. Each failed turn logs at WARNING: run id, attempt, kind
(`no-output` | `checks-failed` | `time-cap`), reason or finding codes.

- [ ] **Step 1:** Failing tests: a fake engine whose first turn fails → the second prompt
  contains the first prompt text; a checks-failed turn → the repair prompt has no first prompt;
  the WARNING log line (caplog) for each kind.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Gate — PASS.
- [ ] **Step 5:** Commit `feat: a retry after a lost turn resends the input`.

### Task 8: Docs

**Files:** `CHANGELOG.md`, `docs/RUNBOOK.md` (sources `ref`, evidence, routing, two ratings, the
two design phases), `docs/components/design-evidence.md` ("Built" section with rulings made
while building), `docs/components/low-level-tdd.md` (slice 3 now includes this work),
`docs/components/document-storage.md` (the three migrations and the table).

- [ ] **Step 1:** Update. **Step 2:** Gate; commit `docs: evidence, routing, two ratings`.

### Task 9: Trial drive (controller; not CI; cap 10 model runs)

- [ ] **Step 1:** Trial instance from this worktree; sources at `origin/main` (push the branch
  and set `ref` on the source if the drive needs unmerged code).
- [ ] **Step 2:** One TDD review with `verified` on drive 2's TDD copy: does it find CON-PRI-03?
- [ ] **Step 3:** The low-level drive on ImportRunner: rounds (parent check first), design 1,
  design 2, one review, the planner check (target 0 questions).
- [ ] **Step 4:** Record in `packages/meridian-core/evals/README.md`; commit.
