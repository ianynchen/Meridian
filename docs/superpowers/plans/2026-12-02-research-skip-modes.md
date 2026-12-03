# Research skip modes (`rule`, `assisted`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `[agents] research_skip` = `ask` | `rule` | `assisted`: in `rule` and `assisted` an agent's check gives each research subject `research` or `skip`; `rule` acts on it, `assisted` shows it in a portal dialog where the owner chooses.

**Architecture:** A new run verb `research-skip` (its own component, `research_check.py`) stores its verdicts in the run record. Starts at PRD and TDD creation call it in the two modes. `rule` chains the existing research run (with a new `skipped` input); `assisted` waits for `POST /documents/{id}/research/choice`, which starts the same research run.

**Tech Stack:** Python 3.13, Postgres (yoyo migrations), FastAPI, Next.js (portal), pytest, vitest.

**Spec:** `docs/superpowers/specs/2026-12-02-research-skip-modes-design.md`

## Global Constraints

- `research_skip` values: `ask` (default), `rule`, `assisted`. `ask` behaves exactly as today: no check runs.
- The check run's verb is `research-skip`, a run verb of the agent type `researcher`; migration `0030-research-skip-verb` adds it to the `agent_run.verb` CHECK (pattern of 0029, rollback `NOT VALID`).
- The check's output: `{"verdicts": [{"subject", "verdict": "research" | "skip", "reason"}]}`, exactly one verdict for each subject that can run with the sources, no verdict for `existing` or `decisions` (code always runs them). One repair turn.
- Stored in `usage["research_skip"] = {"verdicts": [...], "sources": [...]}` plus a result line ("Research suggested: …. Skip suggested: … (reason).").
- Sources: `rule` and `assisted` use every configured source; a new PRD uses the sources given at creation.
- A failed check leaves the `ask` actions and shows the check's reason; `rule` starts nothing after a failed check.
- The `skipped` subjects of a research run are written in the same revision as its claims.
- Choosing to skip a subject that the agent said to research needs the owner's reason (400 without).
- A new PRD drafts by itself after the research or the skip in `rule` and `assisted`, unless a blocking research question waits.
- Test DSN: `postgresql://postgres:postgres@127.0.0.1:$(cat <scratchpad>/devpg.port)/meridian_test`; gate: `env -u MERIDIAN_TEST_DSN scripts/check.sh` chained before each commit.

## Review Focus

1. `research_skip = "assist"` (a typo) must stop `meridian serve` with a clear config error, not fall back silently; test in Task 1.
2. The mode is `ask` but an older check record exists (the mode was switched back): no dialog, no `research_check` on the detail; test in Task 5.
3. The owner presses "Run the research" while the dialog is open, then confirms the dialog: the choice is refused (the research step is done), not a second run; test in Task 4.
4. A choice that names a source that is not configured, or a subject the type does not have: 400; test in Task 4.
5. The server restarts while a check run runs: the start sweep fails it, and the document shows the `ask` actions; test in Task 4 (a failed check row with no verdicts gives the fallback).

---

### Task 1: The setting, the verb and the migration

**Files:**
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`RUN_VERBS`, `VERB_TYPES`, the `[agents]` keys ~L81, `MeridianConfig`, the reader ~L407)
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (~L95, pass the setting to the runner)
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (`DraftRunner.__init__`)
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0030-research-skip-verb.py`
- Modify: the example config file that the RUNBOOK names (`meridian.example.toml` or as found)
- Test: `apps/meridian-cli/tests/test_config.py` (or the file that tests `[agents] web_lookups`), a store test that a `research-skip` run row can be made

**Interfaces:**
- Produces: `RESEARCH_SKIP_MODES = ("ask", "rule", "assisted")` in config.py; `MeridianConfig.research_skip: str` (default `"ask"`); `DraftRunner(..., research_skip: str = "ask")` stored as `self._research_skip`; `"research-skip"` in `RUN_VERBS`, `VERB_TYPES["research-skip"] = "researcher"`.

- [ ] **Step 1: Failing tests:** `test_research_skip_defaults_to_ask`, `test_research_skip_reads_rule_and_assisted`, `test_research_skip_refuses_an_unknown_value` (`research_skip = "assist"` → `ConfigError` naming the three values), `test_research_skip_verb_takes_limits` (`[agents.verbs.research-skip]` with `time_cap_seconds` is accepted); a store test `test_a_research_skip_run_row_can_be_started` (`start_run(doc, "research-skip", None)` succeeds after migrations).
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement** the setting, the verb, the migration (copy 0029's `_recreate_verb_check`, `_OLD` = 0029's list + `'research'`, add `'research-skip'`), the runner parameter and the `serve.py` wiring; add `research_skip = "ask"` with a one-line comment to the example config.
- [ ] **Step 4: Run** the config and store tests; expect PASS.
- [ ] **Step 5: Gate and commit** (`feat: the research_skip setting and the research-skip verb`).

### Task 2: The check run

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/research_check.py`
- Create: `packages/meridian-core/src/meridian/application/assistants/prompts/research-skip.md` (and a repair prompt `research-skip-repair.md`), with front matter (description without ": ", version 1, updated 2026-12-02, hash)
- Modify: `runner.py` (wire the component; `start_research_check`)
- Test: `packages/meridian-core/tests/integration/test_research_check.py`, `packages/meridian-core/tests/unit/test_research_check.py`

**Interfaces:**
- Consumes: `self._research_skip` (Task 1); the subject logic of `start_research` (which subjects run with these sources).
- Produces: `RESEARCH_SKIP_VERB = "research-skip"`; `def check_verdicts(output: Mapping[str, object], subjects: Sequence[str]) -> list[str]` (the problems: a missing subject, an unknown subject, a second verdict for a subject, a verdict not `research`/`skip`, an empty reason); `async def DraftRunner.start_research_check(self, document_id: UUID, sources: Sequence[str]) -> RunRow` (raises as `start_research` for an unknown source or a type with no Research section; the run reads the brief for a PRD with no draft, else the document and its parents, with the source tools and no web); on success `usage["research_skip"] = {"verdicts": [...], "sources": [...]}` and the result line; after the repair turn fails, the run fails with the reason; `def can_run_subjects(...)` or the equivalent shared helper so that `start_research` and the check agree on the subjects (name it in the code; both call it).
- `research-skip.md` holds the rule of research.md §4.5 (research when the brief or a parent asks; when the sources show fewer than 3 examples; when it touches security, payments, privacy, an outside API, a migration or compliance; skip when the sources show a strong pattern and the document adds nothing new of that kind; when not sure, research). Prompt texts must not contain: upload, import, swap, nurse, ward, clerk, late order, order tracker, shift swap, PRI.

- [ ] **Step 1: Failing tests:** unit `check_verdicts` cases (each problem above, and a valid output gives `[]`); integration `test_the_check_stores_a_verdict_for_each_subject_that_can_run` (TDD with sources: verdicts for libraries, architecture, pitfalls only; usage and result line as in Global Constraints), `test_a_bad_check_output_is_repaired_once_then_fails` (second bad output → run `failed`, reason names the problem), `test_the_check_of_a_prd_reads_the_brief` (the prompt holds the brief's problem text).
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement** the component, prompts and `start_research_check`.
- [ ] **Step 4: Run** them and `test_research_runner.py`; expect PASS.
- [ ] **Step 5: Gate and commit** (`feat: the research-skip check run`).

### Task 3: The research run takes skipped subjects; the rule's skip

**Files:**
- Modify: `runner.py` (`start_research`), `research_run.py` (`run_research`), `packages/meridian-core/src/meridian/application/authoring/service.py` (`store_research`, a rule skip)
- Test: `packages/meridian-core/tests/integration/test_research_runner.py`, `test_research_prd.py`

**Interfaces:**
- Produces: `start_research(self, document_id, sources, subjects=None, *, draft_after=False, skipped: Mapping[str, str] | None = None) -> RunRow` (a subject in both `subjects` and `skipped` → `ValueError`); `AuthoringService.store_research(document_id, run_id, claims, subjects, skipped: Mapping[str, str] | None = None)` writes one `skipped` claim per entry in the same revision; `async def AuthoringService.skip_by_rule(self, document_id: UUID, reasons: Mapping[str, str]) -> RevisionRow | None` (actor `engine:meridian`; each subject's claim carries its reason; on a PRD with no revision it records the skip as a research run, as `skip_research` does, and `creation_skip` must accept that record — the draft carries the skipped claims).

- [ ] **Step 1: Failing tests:** `test_a_research_run_writes_its_skipped_subjects_in_the_same_revision` (one revision holds the found claims and a `skipped` claim with the given reason), `test_a_subject_both_asked_and_skipped_is_refused`, `test_the_rule_skips_every_subject_of_a_new_prd_and_the_draft_carries_it` (each claim keeps its own reason).
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `test_research_runner.py`, `test_research_prd.py`, `test_research_gate.py`; expect PASS.
- [ ] **Step 5: Gate and commit** (`feat: a research run writes its skipped subjects; the rule's skip`).

### Task 4: The modes: starts, the `rule` sequence, the choice

**Files:**
- Modify: `runner.py` (`start_prd`, a `_then_rule` sequence, `choose_research`), `service.py` (the read of the latest check), `apps/meridian-api/src/meridian/adapters/api/documents.py` (`create_document`, `start_child` for a TDD)
- Test: `packages/meridian-core/tests/integration/test_research_modes.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `@dataclass(frozen=True) class ResearchCheck: run_id: UUID; state: str; verdicts: list[dict[str, str]]; always: list[str]; sources: list[str]; reason: str | None` and `async def AuthoringService.research_check(self, document_id: UUID) -> ResearchCheck | None` (the newest `research-skip` run while the research step waits — no claim and no skip —, else None); `async def DraftRunner.choose_research(self, document_id: UUID, subjects: Sequence[str], sources: Sequence[str], reason: str | None, actor: Actor) -> RunRow | None` (the research run for `subjects` + always-run subjects with `skipped` = the other verdict subjects: the agent's reason for its `skip` verdicts, else `reason`, required → `ValueError`; no subject and none always runs → `skip_research(document_id, reason, actor)`; refused with `ValueError` when the research step is done, an unknown subject or source; a new PRD gets `draft_after=True`); `start_prd` starts the check (not the research) when the mode is `rule` or `assisted`; the API `start_child` that makes a TDD starts the check in those modes; `rule`: after a succeeded check, the research run starts with the verdicts (and `draft_after` for a PRD), or `skip_by_rule` when every subject is skipped and none always runs (then the PRD's draft).

- [ ] **Step 1: Failing tests:** `test_rule_on_a_new_prd_checks_researches_and_drafts`, `test_rule_skips_all_and_the_prd_drafts`, `test_assisted_on_a_new_tdd_checks_and_waits` (`research_check` holds verdicts; no research run), `test_assisted_choice_runs_the_ticked_subjects_and_skips_the_others` (agent-skip → agent's reason), `test_skipping_a_subject_the_agent_said_to_research_needs_a_reason`, `test_a_choice_after_the_research_step_is_done_is_refused` (Review Focus 3), `test_a_choice_with_an_unknown_source_or_subject_is_refused` (Review Focus 4), `test_a_failed_check_gives_the_ask_actions_and_rule_starts_nothing` (Review Focus 5: a failed check, including one failed by the start sweep), `test_ask_mode_starts_no_check`.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them, the research tests and `apps/meridian-api/tests` (separate pytest calls); expect PASS.
- [ ] **Step 5: Gate and commit** (`feat: the rule and assisted research modes`).

### Task 5: API, portal dialog, docs

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`DocumentDetail.research_check`, `ResearchChoiceIn`), `documents.py` (the detail field; `POST /documents/{document_id}/research/choice`)
- Modify: `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts` (regenerate: `uv run python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json` and `npm run -s gen:api`)
- Modify: `apps/meridian-web/src/app/documents/[id]/page.tsx` (the dialog), a component file for it if the page pattern uses one, its vitest test
- Modify: `docs/components/research.md` (§4.5 sentence "the first session" → its own run before the research; a new section for the three modes), `docs/RUNBOOK.md`, `CHANGELOG.md`
- Test: `apps/meridian-api/tests/test_research_modes_api.py`, the dialog's vitest test

**Interfaces:**
- Consumes: `AuthoringService.research_check`, `DraftRunner.choose_research` (Task 4).
- Produces: `DocumentDetail.research_check: ResearchCheckOut | None` (`run_id`, `state`, `verdicts: list[{subject, verdict, reason}]`, `always: list[str]`, `sources: list[str]`, `reason: str | None`), null unless the mode is `assisted` (Review Focus 2); `POST /documents/{document_id}/research/choice` body `{"subjects": [...], "sources": [...], "reason": str | None}` → 202 `Started` (or 204 when it records a skip), 400 on the `ValueError`s of Task 4.
- The dialog: shown when `research_check` has verdicts; title "The agent suggests research on <subjects>, and to skip <subjects>."; one checkbox per verdict subject, ticked when the verdict is `research`, with the reason; the always-run subjects listed as "always runs"; the source boxes ticked with `sources`; a reason field; Confirm sends the choice; Close hides it (the `ask` actions stay on the page).

- [ ] **Step 1: Failing tests:** API `test_assisted_detail_has_the_check_and_choice_runs_research`, `test_ask_mode_detail_has_no_check` (Review Focus 2), `test_choice_without_a_needed_reason_is_400`; vitest `renders the verdicts ticked as suggested` and `confirm sends the ticked subjects, sources and reason`.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement** the API, regenerate the client types, build the dialog with the house components, write the docs.
- [ ] **Step 4: Run** the API tests, `npx vitest run`, `npx tsc --noEmit`, `npx biome check .`; expect PASS.
- [ ] **Step 5: Gate and commit** (`feat: the assisted research dialog`).
