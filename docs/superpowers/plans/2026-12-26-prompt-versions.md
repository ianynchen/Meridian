# Prompt versions: approve, refuse, go back, automatic (MERIDIAN-260)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner approves a new text of the review prompt on the page "Prompts", the next review uses it, and one press goes back.

**Architecture:** An improvement that ended with a gain is the offer; its row gets the decision and the version number. A small table keeps each choice of the version in use. The prompt module holds the text in use for the process; `PromptVersions` sets it at the start of `serve` and after each decision. A watch in `Improvements` makes the automatic start.

**Tech Stack:** Python 3.13, PostgreSQL, FastAPI, Next.js, OpenTelemetry metrics.

**Spec:** `docs/superpowers/specs/2026-12-25-self-improving-prompts-design.md` ("1. Start", "6. Approve", "What it reports", "When Meridian itself is updated")

`C` = `packages/meridian-core/src/meridian`. `T` = `packages/meridian-core/tests`. `I` = `C/application/improvement`. `W` = `apps/meridian-web/src`.

**Not here:** the control TDDs, the invented value and real documents (MERIDIAN-264).

## Global Constraints

- Only the owner approves, also after an automatic start. Everything is in the portal; there is no command.
- An offer: state `ended`, outcome `clearly-better` or `smaller-gain`, no decision, `base_texts` fit the files of now, and `start_texts` are the texts in use. At most one: the newest.
- No improvement starts while an offer waits. "Use this version" is refused while an improvement runs or an offer waits.
- The version number: `max(version of review-system.md, highest stored version) + 1`, assigned in the transaction of the approval.
- A review at work ends with the text that it started with. The next one uses the new text, with no restart.
- When a file of the review prompt changes, the file is in use again; the next improvement starts from it and tries the stored text first.
- `improve_start` is `"manual"` (default) or `"automatic"`. After an improvement that failed or was stopped, nothing starts by itself until the owner presses "Evolve".
- The texts in use never change for a replay: `texts_under_test` wins.
- Metrics and traces have numbers, names and versions only; no text of a document or a prompt. A metric never breaks an appraisal.
- One responsibility for each class and file; a part gets what it needs by a small protocol or a callable. Telemetry is at the edges.
- `review-system.md` and its three parts do not change in this work.
- UI: impeccable, the current style, and a screenshot check at 1280 and 390 px.
- Only `_test` databases. No real model in CI. Run no command that deletes. Read nothing under `~/.config`.

## Review Focus

1. A second press of "Approve", or a press in an old tab after a refusal: 409 with the reason, and one version only (Tasks 2 and 4).
2. Meridian restarts after an approval: the approved text is in use before the first review (Task 2).
3. An update of Meridian changes a prompt file: the file is in use, and the page says so (Task 2).
4. Automatic, and a usage limit ends the improvement as failed: it does not start again each minute (Task 3).
5. An approval while a review is at work: that review does not mix two texts (Task 1).

---

### Task 1: The prompt module knows the version in use

**Files:** Modify `C/application/assistants/prompts/__init__.py`, `C/application/assistants/sessions.py` (the key of `_typed`). Test: `T/unit/test_prompt_parts.py`, `T/integration/test_session_prompts.py`.

**Produces:**
- `use_version(texts: Mapping[str, str] | None, version: int = 0) -> None`: for the process; None is the files.
- `texts_in_use(names: Sequence[str]) -> dict[str, str]`: the version in use, else the files; never a text under test. `part_texts` stays "as on disk".
- `review_files() -> dict[str, str]`: the bodies of `review-system.md` and `REVIEW_PARTS`, as on disk.
- `review_prompt_version() -> int`: the version in use, else that of `review-system.md`.
- `active_prompts()` and `named_prompts()` give a stored text its own version. The process remembers `(file, hash) -> version`, so a run that started before a change keeps its number. A text under test has version 0.

- [ ] **Step 1: Failing tests.**

```python
def test_a_version_in_use_takes_the_place_of_the_file_and_has_its_number(): 
    use_version({"review-find.md": "Alpha."}, 12)
    assert "Alpha." in review_system()
    assert ("review-find", 12) in {(p.name, p.version) for p in active_prompts()}
    use_version(None)
    assert "Alpha." not in review_system()

def test_a_text_under_test_wins_and_has_version_0(): ...      # inside texts_under_test, with a version in use
def test_a_file_that_the_version_does_not_have_is_read_from_disk(): ...
async def test_the_next_review_of_the_same_runner_uses_the_new_version(): ...   # two reviews, use_version between; the sessions list 1 and 12
async def test_a_review_at_work_keeps_its_text_also_in_the_repair_turn(): ...
```

An autouse fixture in `T/conftest.py` calls `use_version(None)` after each test.
- [ ] **Step 2:** Run them: FAIL, `use_version` is not defined.
- [ ] **Step 3:** Implement. For `review`, the key of `_typed` gets the hash of the texts that `review_system()` would read now. No new runner is needed.
- [ ] **Step 4:** Run the files above and `test_review_runner.py`: PASS. **Step 5:** Commit.

### Task 2: The versions, in the database and as a service

**Files:** Create migration `0057-prompt-versions.py`, `I/versions.py`, `C/adapters/store/prompt_versions.py`. Modify `I/ports.py`, `I/improvements.py` (`start` stores `base_texts`), `C/adapters/store/improvements.py`. Test: `T/integration/test_prompt_versions.py`.

Migration: `improvements` gets `base_texts jsonb NOT NULL` (old rows: their `start_texts`, because until now each started from the files), `decision text CHECK (decision IN ('approved','refused'))`, `decided_by text`, `decided_at timestamptz`, `decision_reason text`, `version int`, with a unique index on `(prompt, version)` and a check: `version` exists only and always for `approved`. New table `prompt_choices (id bigserial, prompt text, improvement_id uuid NULL REFERENCES improvements, chosen_by text, chosen_at timestamptz)`: the newest row counts; NULL is the file.

**Produces:**

```python
@dataclass(frozen=True)
class PromptVersion:
    version: int
    improvement_id: UUID | None      # None: the files of Meridian
    in_use: bool
    usable: bool                     # False: a file has changed since it was made
    decided_by: str | None
    decided_at: datetime | None

class PromptVersions:                # I/versions.py
    async def load(self) -> None                            # at the start of serve: sets the version in use
    async def offer(self) -> Improvement | None
    async def versions(self) -> list[PromptVersion]         # the highest number first, the file included
    async def approve(self, improvement_id: UUID, by: Actor) -> int
    async def refuse(self, improvement_id: UUID, reason: str, by: Actor) -> None
    async def use(self, improvement_id: UUID | None, by: Actor) -> None
    async def refusals(self) -> list[str]                   # the newest five reasons
    async def left_text(self) -> dict[str, str] | None      # the chosen text that no longer fits the files
```

`approve`, `refuse` and `use` raise `LookupError` (unknown id) and `NotPossible` (with the reason). Each is one transaction; `use_version` comes after the commit. `base_texts` fit when each file in it has the same text now (an old row has only the three parts).

- [ ] **Step 1: Failing tests**, with a real test database: approve sets version 12 and the text in use; a second approve raises `NotPossible` and 12 stays the only one; two approvals at the same time give one version; refuse needs a reason that is not blank; `use(None)` and back; `use` while one runs, and while an offer waits; a new `PromptVersions` with `load()` gives the approved text (a restart); a changed file: the file is in use, `usable` is False, `left_text()` gives the text; an old row of 0056 is an offer; an improvement that started from another version is no offer.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS. **Step 5:** Commit.

### Task 3: The start: from the version in use, not while an offer waits, and automatic

**Files:** Modify `I/improvements.py`, `I/improver.py`, `I/proposer.py`, `improve.md` and `improve_prompt`, `apps/meridian-cli/.../config.py`, `settings.py`, `serve.py`, `apps/meridian-api/.../settings.py`. Test: `T/integration/test_improvements.py`, `T/unit/test_improver.py`, `test_improvement_proposer.py`, `apps/meridian-cli/tests/test_config.py`, `test_settings_file.py`, `test_serve.py`.

**Produces:**
- `ImprovementSettings.automatic: bool = False`; `Readiness.offer: bool` and `Readiness.automatic: bool`. `ready` is False while an offer waits; `start` then raises `NotReady("A new text waits for your decision")`.
- `MakeImprover = Callable[[Order], ...]`, `Order(rounds: int, refusals: Sequence[str], first: Mapping[str, str] | None)`. `first` is the first proposal, with the reason "The text that was in use before Meridian changed."; it passes `text_problems` or is left out.
- `Improvements.watch(every: float = 60.0) -> None`: starts the background check; `aclose` ends it. It starts an improvement by `engine()` when `automatic`, ready, and the newest improvement is not `failed` or `stopped`. An error is logged and the watch goes on.
- `serve` calls `versions.load()` in `prepare`, and `watch()` after `_end_interrupted`.

- [ ] **Step 1: Failing tests:** the start texts are the version in use; no start while an offer waits; the prompt of the proposer has the refusal reasons; `first` is tried in round 1; the watch starts one when automatic and none when manual; none after `failed`, until a start by hand ended; a database error in one check does not end the watch; `improve_start = "sometimes"` is a config error that names both values; the setting survives save and load.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS. **Step 5:** Commit.

### Task 4: The API

**Files:** Modify `apps/meridian-api/.../prompts.py`, `schemas.py`, `documents.py` (`AppDeps.prompt_versions`), `apps/meridian-web/openapi.json`, `W/lib/generated/api.d.ts`. Test: `apps/meridian-api/tests/test_prompts.py`.

| Route | Answer |
|---|---|
| `GET /prompts/review` | also `offer: UUID | null` and `versions: [PromptVersionOut]`; `version` is the one in use |
| `POST /prompts/review/improvements/{id}/approve` | 200 `{version}`; 404; 409 with the reason |
| `POST /prompts/review/improvements/{id}/refuse`, `{reason}` | 204; 404; 409; 422 for a blank reason |
| `POST /prompts/review/version`, `{improvement_id: UUID | null}` | 204; 404; 409 |

`ImprovementOut` gets `decision`, `decided_at`, `decision_reason` and `version`.

- [ ] Failing tests for each row and code, implement, PASS, regenerate the client, commit.

### Task 5: The page, the header and the settings

**Files:** Create `W/app/prompts/Offer.tsx` (Approve, Refuse with its reason), `W/app/prompts/Versions.tsx`. Modify `W/app/prompts/page.tsx`, `W/lib/improvement.ts`, `W/lib/promptsApi.ts`, `W/app/Evolve.tsx`, `W/app/settings/ImprovementFields.tsx`, `W/app/globals.css`. Test: the `*.test.ts` files beside them.

- The layout of the design, section 6. The offer is the newest block; its numbers and changed text are `ImprovementView`.
- "Approve" and "Use this version" ask one time (`Ask`): "The next review uses this text." "Refuse" opens a field for the reason; blank keeps the button off.
- Header: an offer shows the link "Check new prompt" on the ground `you` in place of the button. `announcement`: "A new text waits for you."
- The lead "A better text cannot be used yet" goes. A refused one shows "Refused: <reason>". When a stored text was left because of an update: "Meridian was updated, so its own text is in use again. The next improvement tries your text first."
- Settings: "Start" with the two choices "Manual" and "Automatic"; help: "Automatic: an improvement starts when enough reviews are judged. It takes about 2 hours. You approve each result."

- [ ] Failing tests of the pure functions and the rendered HTML, implement, PASS. Screenshots of the states: offer, refused, two versions, update, automatic, and the header, at 1280 and 390 px; correct what one look shows. Commit.

### Task 6: What it reports

**Files:** Modify `C/application/review_quality.py`, `C/application/assistants/appraisal.py`, `runner.py`, `I/telemetry.py`, `apps/meridian-cli/.../telemetry.py`, `grafana/meridian.json`. Create `C/application/assistants/review_score.py`. Test: `T/integration/test_review_quality.py`, `test_appraisal.py`, `T/unit/test_prompt_metrics.py`, `T/integration/test_improvement_telemetry.py`.

- Review quality: the reviews group by the hashes of all files of the review prompt; the version shown is the highest one among them.
- `Appraiser(..., on_judged: Callable[[Group, Sequence[AppraisalRow]], Awaitable[None]] | None = None)`, called after a save; its error is logged. `review_score.py` measures each full review with `meridian.evaluation.score`: `2 × useful / (2 × useful + bad + not asked)`, `meridian.improvement.step="real"`, `meridian.improvement.text="v12"`, `meridian.improvement.case=<document type>`. The agent's own answers count.
- A replay measures nothing as `real`. "Prompts in use" shows the stored version.
- A log line and a span event for approve, refuse and "use this version", with the version and no text.
- Grafana: "Evolution score" shows one line for each version of the real reviews. The description says that their score has no part for known defects, so compare it only with itself.

- [ ] Failing tests, implement, PASS, commit.

### Task 7: Documentation and the check with the first real result (the controller)

- `docs/components/prompt-improvement.md` (§5, §6, §8), `docs/RUNBOOK.md` (`improve_start`).
- On the test database of the first real improvement: its result is the offer. Approve it in the portal, run one real review, and see version 12 in its session, on "Review quality" and in the metrics. Go back to the file, and run one more. No new improvement, so the cost is two reviews.
- Final review of the whole branch, one fix wave, the full gate, the PR.
