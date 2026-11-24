# Review Fitness — Slice 3a.1: AC Outcome Rules — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The details step writes fewer, sharper ACs: each checks a direct outcome of its requirement, twins are merged, and a requirement with no behaviour of its own is merged; the draft eval counts these three defects.

**Architecture:** Prompt text in `details.md` and three new judge counts in `evals/draft_eval.py`. No declaration change (slice 3b owns v11). The review side of these rules is slice 3b (FRD criteria `testable` and `lane`).

**Tech Stack:** Markdown prompts, pytest, the evals.

**Spec:** owner rulings of 2026-11-23 (this session): no limit on the number of ACs; merge small requirements and twin ACs; an AC must be a direct outcome of its requirement ("the progress display is UI, not an outcome"). `docs/components/review-fitness.md` §6 (3a/3b split).

## Global Constraints

- No limit on the number of ACs, and no number in the prompt.
- Prompt examples come from the shift-swap domain that `revise-system.md` uses, never from PRD import (the eval fixture).
- An AC that fails the outcome test is not deleted silently: it becomes its own requirement when a user needs it, or it is left to the design when it is a choice of how the product shows something.
- No change to `domain/docmodel/*.yaml`.
- `_test` DB only. Never read `~/.config/meridian/meridian.toml` or `~/.config/tradewind/live-tests.env`.
- Gate before commit, chained: `scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit …`. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. The rules must not remove the behaviours slice 3a added (cancel, failure part way, a second run at the same time): those are outcomes of their requirements. The eval checks that the scenario coverage stays 3 of 3.
2. `details_note` must keep no `$` other than `$feature`.

---

### Task 1: The rules and the judge counts

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/details.md`
- Modify: `packages/meridian-core/evals/draft_eval.py` (`FRD_JUDGE_SCHEMA`, `summary`), `packages/meridian-core/evals/README.md` (E2 row)
- Test: `packages/meridian-core/tests/unit/test_prompts.py`

**Exact texts.** In `details.md`, add to the first bullet list (after "Every requirement and every NFR names $feature in its `feature` field."):

```
- Each requirement has a behaviour of its own. When a requirement only adds a detail to
  another requirement, merge it into that requirement.
```

In `details.md`, add at the start of "## Acceptance criteria" (before its first bullet):

```
- Each acceptance criterion checks a direct outcome of its requirement. Test it: if the
  criterion failed, would the requirement still be met? If yes, it is not a criterion of
  this requirement. Make it a requirement of its own when a user needs it. Leave it to
  the design when it is a choice of how the product shows something. Example: "a spinner
  shows while the swap is saved" is not an outcome of "a nurse requests a swap, and the
  ward manager sees the request".
- Write one acceptance criterion for each distinct behaviour. When input variants give
  the same result, cover them in one criterion. Example: "given a swap request made on
  the phone or on the ward PC".
```

In `FRD_JUDGE_SCHEMA`, add three required properties:
- `non_outcome_acs`: array of strings, description "AC ids where the requirement would still be met if the AC failed (for example a display detail).".
- `twin_acs`: array of strings, description "AC ids that repeat the behaviour of another AC of the same requirement with a different input and the same result; list only the extra ones, not the first.".
- `merge_reqs`: array of strings, description "Requirement ids that have no behaviour of their own and only add a detail to another requirement.".

In `summary` for the FRD arm, add `"non_outcome_acs": len(...)`, `"twin_acs": len(...)`, `"merge_reqs": len(...)`.

- [ ] **Step 1: Failing tests** in `test_prompts.py`, whitespace-collapsed as the file's existing tests do:
  - `test_details_note_merges_requirements_without_a_behaviour`: contains "Each requirement has a behaviour of its own" and "merge it into that requirement".
  - `test_details_note_has_the_direct_outcome_test`: contains "checks a direct outcome of its requirement", "would the requirement still be met?" and "Leave it to the design".
  - `test_details_note_merges_twin_criteria`: contains "one acceptance criterion for each distinct behaviour" and "cover them in one criterion".
  - `test_details_examples_avoid_the_import_domain`: `details_note("FEAT-ACME-01").lower()` contains none of "import", "upload", "pdf", "markdown".
- [ ] **Step 2: Run; expect FAIL.** `uv run pytest packages/meridian-core/tests/unit/test_prompts.py -v`
- [ ] **Step 3: Edit `details.md`, the schema and `summary`.**
- [ ] **Step 4: Run; expect PASS.** Same command; then the import smoke check `uv run python -c "import sys; sys.path.insert(0,'packages/meridian-core/evals'); import draft_eval"`. Do not run the eval.
- [ ] **Step 5: README.** Extend the E2 row: the `frd` arm also counts ACs that are not a direct outcome of their requirement, twin ACs, and requirements to merge.
- [ ] **Step 6: Gate and commit:** `git add -A packages/meridian-core docs/superpowers/plans/2026-11-23-ac-outcome-rules.md && scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit -m "feat(prompts): each AC checks a direct outcome; twins and small requirements merge"`

### Task 2: Eval (controller)

- [ ] The three new counts have no earlier value. First run E2 `frd` (3 runs) on the 3a prompts with the new judge: a temporary worktree at `origin/main` with this branch's `evals/draft_eval.py` copied in. That is the before value.
- [ ] Run E2 `frd` (3 runs) on this branch. Compare with "After review-fitness slice 3a" (54 ACs, 4.0 metric, 2.7 slow, cancel 3/3, concurrent 3/3). Record "After slice 3a.1" in the README, with the three new counts. Gate, commit, push, PR.
