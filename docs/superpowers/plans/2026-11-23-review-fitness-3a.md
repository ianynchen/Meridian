# Review Fitness — Slice 3a: FRD Drafting Rules and the Options Check — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The details step drafts ACs that are cheap to check, names PRD metrics instead of copying them, and walks each user path; the options step checks each option against the NFR targets and the current architecture before the owner sees it.

**Architecture:** Prompt text only. The options step does not receive Binnacle's promoted decisions (only the review does, `runner.py:995`), so its check covers the NFR targets and Current Architecture; the review's `options` criterion (slice 3b) checks the decisions.

Prompt text only, in `details.md` and `options.md`. No declaration change: every declaration change (the AC guidance, the FRD lane line, the classes) goes into v11 in slice 3b, so that one slice owns one version.

**Tech Stack:** Markdown prompts, pytest, the evals in `packages/meridian-core/evals/`.

**Spec:** `docs/components/review-fitness.md` §6 step 1 and §7 ruling 2; `docs/components/review-quality.md` §3.

## Global Constraints

- No change to `domain/docmodel/*.yaml` or the declaration model (slice 3b owns v11).
- The exact prompt texts below are verbatim. Keep the existing lines of both prompts.
- Prompts name no document type and no section that the parent or this document does not declare (the rule of `instructions.py`); `details.md` and `options.md` already name their sections, so this holds.
- The "Ask or decide" rules of `revise-system.md` stay: a limit that changes what a user can do is asked, not invented.
- `_test` DB only. Never read `~/.config/meridian/meridian.toml` or `~/.config/tradewind/live-tests.env`.
- Gate before commit, chained: `scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit …` (never `;`, never a pipe). Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. The scenario walk must not produce ghost cases: it names only what a real user of this product can do, and asks the owner for a limit instead of inventing one. The text says both; a test asserts both sentences are present.
2. The options rule must not tell the agent to choose or reject an option (the owner does that). "Mark" is not "reject": an option that fails an NFR keeps the state `candidate`. A test asserts the text keeps "Do not choose an option, and do not reject one".
3. `details_note(feature)` still substitutes `$feature` everywhere (the new text uses no `$` other than `$feature`, else `Template.substitute` raises).

---

### Task 1: The two prompts

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/details.md`
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/options.md`
- Test: `packages/meridian-core/tests/unit/test_prompts.py`

**Exact texts.**

Append to `details.md`, after the existing bullet list and before "Suggest nothing for other features.":

```
## Acceptance criteria

- Each acceptance criterion is checked on one input, or a small fixed set, by an
  automated test or by one person in a few minutes.
- Do not restate a PRD goal metric or a PRD NFR as an acceptance criterion. Name it by
  its id.
- When the product cannot measure that metric yet, write a requirement that it records
  the data. Example: "Meridian records each block that the operator moves to another
  section while reviewing an imported draft."

## Walk each user path

Walk the path of a real user of $feature, step by step. At each step, consider what the
input can be (its size, empty, wrong type), an interruption (cancel, failure part way),
and a repeat or a second run at the same time. Consider only what a real user of this
product can do. For each case that the document does not cover, write a requirement, or
ask the owner when it is the owner's choice. Do not invent a limit: ask for it.
```

Append to `options.md`, as new bullets at the end of "## What you must do" (before "Examples of three options"):

```
- Check each option before you suggest it. For each NFR of the PRD and the FRD, say in
  `nfr_fit` whether the option meets its target and why, in one sentence each.
- Check each option against the Current Architecture section. Say in `risks` where the
  option conflicts with an entry.
- Do not suggest an option that cannot meet an NFR target. When no option can meet a
  target, say so in `nfr_fit` of each option, keep the state `candidate`, and ask the
  owner in Open Questions.
- When a fact that the check needs is missing, ask the owner in Open Questions. Do not
  guess it.
```

- [ ] **Step 1: Write the failing tests** in `test_prompts.py` (read it first and follow its style):
  - `test_details_note_has_the_ac_rules`: `details_note("FEAT-ACME-01")` contains "one input, or a small fixed set", "Name it by\n  its id" (or compare after collapsing whitespace — use the file's existing helper if it has one), and "records\n  the data".
  - `test_details_note_walks_each_user_path_without_ghosts`: the note contains "Walk the path of a real user of FEAT-ACME-01", "Consider only what a real user of this\nproduct can do" (whitespace-collapsed) and "Do not invent a limit: ask for it."
  - `test_details_note_substitutes_every_placeholder`: no "$" remains in `details_note("FEAT-ACME-01")`.
  - `test_options_check_each_option_before_suggesting`: the options note (the function at `prompts/__init__.py:148`) contains "Check each option before you suggest it", "nfr_fit", "Current Architecture section", and "ask the\n  owner in Open Questions" (collapsed).
  - `test_options_still_leave_the_choice_to_the_owner`: it still contains "Do not choose an option, and do not reject one" and "keep the state `candidate`".
- [ ] **Step 2: Run; expect FAIL.** `uv run pytest packages/meridian-core/tests/unit/test_prompts.py -v`
- [ ] **Step 3: Edit the two prompt files** with the exact texts.
- [ ] **Step 4: Run; expect PASS.** Same command, then `uv run pytest packages/meridian-core/tests/unit -q`. If a test elsewhere pins the old full text of either prompt, update its expected text to the new file content.
- [ ] **Step 5: Gate and commit** (the spec and plan files are already committed on this branch): `git add packages/meridian-core && scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit -m "feat(prompts): details drafts cheap ACs and walks each user path; options are checked before they are shown"`

### Task 2: Evals (controller, not a subagent)

- [ ] **Step 1:** Run E2 `frd` (3 runs): `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run python packages/meridian-core/evals/draft_eval.py frd 3 <scratch>/e2-frd.json`. Compare with "After review-quality slice 2" in `evals/README.md`: metric ACs 8.3, slow ACs 4.3, size limit 1/3, cancel 0/3, concurrent 0/3.
- [ ] **Step 2:** The options rule has no eval until the TDD fixture exists (spec §6 step 4); say so in the README.
- [ ] **Step 3:** Add "After review-fitness slice 3a" to `evals/README.md`. Gate, pre-commit, commit, push, open the PR (it carries both specs, this plan and the prompts), with the before/after table in the body.
