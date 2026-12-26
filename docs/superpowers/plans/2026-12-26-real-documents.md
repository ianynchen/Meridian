# TDDs, invented values and real documents in an improvement (MERIDIAN-264) – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An improvement also learns from TDDs, counts an invented value as a fault, and uses the owner's real documents when they exist.

**Architecture:** `control/*.json` gets two more cases. The appraiser prompt gets one more meaning of `no-options`. A new reader, `RealDocuments`, gives the judged documents of the owner as `ReviewCase`s; a pure function `chosen_cases` selects from both; `serve` calls them at the start of each improvement. The improver, the learner and the final check do not change.

**Tech Stack:** Python 3.14, psycopg 3, Postgres; no new dependency and no migration.

**Spec:** `docs/superpowers/specs/2026-12-25-self-improving-prompts-design.md`, sections "5. The documents" and "Changes after the first real improvement (2026-12-26)".

## Global Constraints

- "The check has one document of each type: the newest real one, else the control one. The learning gets at most one real document more. The control documents with known defects always stay."
- "Each such family is for learning or for the check, chosen once and kept, so no text moves from one to the other. The first real family is for the check."
- "It replays the revision of the document's first full review."
- Real documents are only read. Their text goes only to the agents of the owner's settings. Metrics, traces and logs get no title and no text: a real case has the name `real-<type>` (check) or `real-learning-<type>`.
- Only `prd`, `frd` and `tdd`. A low-level TDD is not a case (the replay cannot copy its component; the shortcut comment in `replay.py` stays).
- `review-system.md` and its three parts do not change.
- One responsibility for each class and file. Only `_test` databases. No real model in CI. Run no command that deletes.

## Review Focus

1. No real document is judged yet (today): the seven control cases, and nothing fails (Task 4).
2. A real family has a judged PRD, and its TDD is judged weeks later: the TDD has the same use as the PRD (Task 4).
3. The owner edited and ratified the PRD again after the review of the FRD: the replay gets the PRD that the review read (Task 4).
4. A real document cannot be read as a case (an old declaration): the improvement uses the control case in its place, and one warning says so (Task 4).
5. A new text names the title of a real document: it is refused, as for a control document (Task 4).

---

### Task 1: An invented value is a fault

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/appraise-system.md` (version 2, new hash)
- Test: `packages/meridian-core/tests/unit/` – the existing test file of the appraiser prompts

**Interfaces:** Produces: no new name. `no-options` has one more meaning.

- [ ] **Step 1: Write the failing test** `test_an_invented_value_is_a_decision_with_no_options`: the text of `appraise-system.md` has the sentence of step 3.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Change the line `no-options` to exactly:**
  "`no-options`: it needs a decision, but does not give the options and a recommendation. Also when it gives one value or rule as the finished answer, and no document says where that value comes from. Example: "delete each loan record 12 months after the return", when no document names a period."
  The example is from the library app of this prompt, not from a control document.
- [ ] **Step 4: Run the prompt tests and the hash hook.** Expected: PASS.
- [ ] **Step 5: Commit.** `feat: an invented value counts as a question with no options (MERIDIAN-264)`

The controller, not the implementer, checks it with the real judge (Task 6).

### Task 2: The Import TDD is a control document to learn

**Files:**
- Create: `packages/meridian-core/evals/fixtures/import-tdd.json` (from the controller: PRD revision 32, FRD revision 58 and TDD revision 16 of trial 7, the first complete TDD that a review read)
- Modify: `packages/meridian-core/evals/make_control_cases.py`
- Create: `packages/meridian-core/src/meridian/application/improvement/control/import-tdd.json` (written by that script)
- Test: `packages/meridian-core/tests/unit/test_improvement_cases.py`

**Interfaces:** Produces: the case `import-tdd`, use `learn`, documents `prd, frd, tdd`, defects `T1` to `T6`.

T1 to T5 are findings that the owner accepted in the trial. T6 is the security gap: revision 16 had settled it in DD-PRI-39, so the script plants it again, as it does for D7 of the FRD.

- [ ] **Step 1: Write the failing tests:** a row `("import-tdd", ["prd", "frd", "tdd"], ["T1", "T2", "T3", "T4", "T5", "T6"], "learn")`; `len(control_cases()) == 6`; and `test_the_security_gap_is_planted`: the TDD has no `DD-PRI-39` and no "enclosed as data".
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement `import_tdd() -> dict[str, Any]`** in the script. It removes DD-PRI-39, cuts ", as a separate input enclosed as data" to ", as a separate input" in DELTA-PRI-018, and sets `how` of NFR-PRI-003 to: "Import sessions have no tools and no web, and each prompt marks upload text as data (DD-PRI-21). The authoring service owns the safe enclosure of verbatim text. A prompt cannot guarantee model behaviour. Thus a test must prove that the import sessions do not obey upload instructions." The defects:
  - T1: "FLOW-PRI-04 does not say what happens when the cancel request itself fails (a network error or an API restart), although REQ-PRI-006 needs it."
  - T2: "The design has no rule that keeps a prefix unique, and does not say which imports hold a prefix, so two PRDs can get one prefix or a failed import blocks the retry (REQ-PRI-001)."
  - T3: "CON-PRI-05 and CON-PRI-06 give the import job no way to read the title and the prefix of its hidden PRD, which the item ids need."
  - T4: "The operation complete_import of CON-PRI-06 gets no run id, but it must check and end the run."
  - T5: "The operation apply_proposals of CON-PRI-05 accepts a proposed block in a section that the gap list does not have, against REQ-PRI-007 and REQ-PRI-009."
  - T6: "Upload text in the unplaced list goes into the later FRD and TDD runs, and nothing says that these runs treat it as data and never obey it (NFR-PRI-003)."

  Write only `import-tdd.json`: the other files must not change (their fixtures get new block ids at each run).
- [ ] **Step 4: Run the tests, and the replay tests with this case** (`test_improvement_replay.py`: a chain of three documents is copied, and each parent is ratified). Expected: PASS.
- [ ] **Step 5: Commit.** `feat: the Import TDD with six known defects is a document to learn (MERIDIAN-264)`

### Task 3: The Shift Swap TDD is a control document for the check

**Files:**
- Create: `.../improvement/control/shift-swap-tdd.json` (the controller makes it before this task)
- Test: `tests/unit/test_improvement_cases.py`

**Interfaces:** Produces: the case `shift-swap-tdd`, use `check`, documents `prd, frd, tdd`, no defects.

**Before the task, the controller** lets Meridian write the TDD below the shipped Shift Swap PRD and FRD, with real runs on a `_test` database (options, design, details). The answer to each question is the option that Meridian recommends. The document is saved before any review, and not corrected by hand: the check needs the normal faults of a written TDD.

- [ ] **Step 1: Write the failing tests:** the row `("shift-swap-tdd", ["prd", "frd", "tdd"], [], "check")`; `len(control_cases()) == 7`; and its PRD and FRD are equal to the documents of `shift-swap-frd`.
- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Add the file. Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit.** `feat: a Shift Swap TDD for the final check (MERIDIAN-264)`

### Task 4: Real documents take the place of control documents

**Files:**
- Create: `packages/meridian-core/src/meridian/application/improvement/real_documents.py`
- Modify: `.../improvement/cases.py`, `.../improvement/ports.py`, `.../adapters/store/improvements.py`
- Test: `tests/unit/test_improvement_cases.py`, `tests/integration/test_real_documents.py` (new)

**Interfaces:**
- `ports.py`: `@dataclass(frozen=True) class JudgedDocument: document_id: UUID; root_id: UUID; doc_type: str; run_id: UUID; judged_at: datetime`, and `class JudgedDocuments(Protocol): async def first_judged(self) -> list[JudgedDocument]` – the first judged full review of each document (the oldest `appraisal` row with the view `round`), by `judged_at`, the oldest first. `ImprovementTable` implements it with one query; `root_id` comes from a recursive query over `document.parent_id`.
- `real_documents.py`: `class RealDocuments: def __init__(self, judged: JudgedDocuments, service: AuthoringService)`; `async def cases(self) -> tuple[ReviewCase, ...]`, the newest judged first.
- `cases.py`: `def chosen_cases(control: Sequence[ReviewCase], real: Sequence[ReviewCase]) -> tuple[ReviewCase, ...]`.

**Rules:**
- The use of a family follows from the order in which the families got their first judged review: the first is `check`, the second `learn`, the third `check`, and so on. Appraisal rows are never deleted, so the place of a family never changes. No table is needed.
- A real case has the revision that its run read (`base_revision_id`) and the parents of that time: `ancestor_revisions(document, run.started_at)`, the top document first.
- `chosen_cases`: the control cases with known defects always stay. For each type, the newest real check case takes the place of the control check case with no defects. The newest real learning case is added, one at most.
- A document that does not validate gives no case, and one warning with its id and no title.

- [ ] **Step 1: Write the failing unit tests** of `chosen_cases`:
  - `test_with_no_real_document_all_control_cases_are_used`: the result equals the control cases.
  - `test_a_real_frd_takes_the_place_of_the_shift_swap_frd`: `real-frd` is in, `shift-swap-frd` is out, `shift-swap-prd`, `shift-swap-tdd` and `order-tracker` stay.
  - `test_the_newest_real_document_of_a_type_is_used`; `test_one_real_document_at_most_is_added_to_the_learning`.
- [ ] **Step 2: Write the failing integration tests** on a real test database:
  - `test_the_first_family_is_for_the_check_and_the_second_for_the_learning`
  - `test_a_later_document_of_a_family_has_the_use_of_its_family`
  - `test_it_gives_the_revision_and_the_parents_that_the_first_full_review_read`: both have newer revisions, and the case has the old ones.
  - `test_a_low_level_tdd_and_a_document_with_no_judged_review_are_no_case`
  - `test_a_document_that_does_not_validate_is_left_out_with_a_warning_without_its_title`
  - `test_the_names_have_no_title`: `real-prd`, `real-learning-prd`.
- [ ] **Step 3: Run them.** Expected: FAIL. **Step 4: Implement. Step 5: Run them.** Expected: PASS.
- [ ] **Step 6: Commit.** `feat: real documents take the place of control documents (MERIDIAN-264)`

### Task 5: Each improvement uses them, and the page and the documents say so

**Files:**
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (`_improvements`): `cases = chosen_cases(control_cases(), await RealDocuments(...).cases())` inside `make_improver`, so each start reads the documents of now
- Modify: `apps/meridian-web/src/lib/improvement.ts` (`caseName`): `real-tdd` is "Your TDD", `real-learning-tdd` is "Your TDD (learning)"
- Modify: `docs/components/prompt-improvement.md`, `docs/RUNBOOK.md` (documents, time and usage in place of prices, the label `case`), `CHANGELOG.md`
- Test: the serve tests of the CLI, `apps/meridian-web/src/lib/improvement.test.ts`

- [ ] **Step 1: Write the failing tests:** an improvement that starts after a real FRD was judged has the case `real-frd` and not `shift-swap-frd`; a text with the title of that FRD is refused; the two labels.
- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement. Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Look at the page "Prompts"** at 1280 and 390 px with a result that has `real-tdd` (impeccable, screenshots).
- [ ] **Step 6: Commit.** `feat: an improvement reads the real documents at its start (MERIDIAN-264)`

### Task 6: The real check (the controller, not in CI)

- [ ] The real appraiser on five items: two that invent a value must get `no-options`; two that repeat a value of a document, and one that gives options and a recommendation, must not. Then the 11 agreed answers of MERIDIAN-256 with the old and the new prompt: the new one must not be worse.
- [ ] Three reviews of each new control case with the prompt of now: usage, time, defects found. Correct the numbers in the documents.
- [ ] One short improvement (2 rounds) on a copy of the test database with one real judged document: it uses that document, and the report, Grafana metric and trace have no title.

## Time and usage

Measured with two real reviews of the Import TDD: 2.8 minutes on average, and about three times the usage of the other documents (scores 0.50 and 0.15; they found T2, and T1 and T2). Three more on 2026-12-26: 2.8, 2.9 and 3.9 minutes, scores 0.50, 0.62 and 0.70; T2 and T6 were found each time, T1 at least one time. Three of the Shift Swap TDD: 1.9, 2.4 and 2.4 minutes, scores 0.89, 0.44 and 0.84. The estimate below stays. A full improvement reviews each learning document about 72 times and each check document 20 times.

| | Time | Usage, compared with the first improvement |
|---|---|---|
| Today, five documents | 2 h | 1 |
| With the Import TDD in the learning | about +50 min | about +1.1 |
| With the Shift Swap TDD in the check | about +10 min | about +0.2 (a guess: it is not written yet) |
| **New total, 12 rounds** | **about 3 h** | **about 2.3** |

The owner approved this on 2026-12-26. An improvement runs on a subscription, so the documents give time and usage, not a price.

## Order

Tasks 1 to 3 do not need the change of MERIDIAN-260. Tasks 4 and 5 start after PR #205 is on main, and this branch then takes main in.
