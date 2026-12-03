# Research skip modes: `rule` and `assisted`

Status: approved by the owner, 2026-12-02. Builds the `rule` mode of research.md §4.5
(owner ruling 9) and adds a third mode, `assisted` (owner, 2026-12-02).

## Why

Today the research step has one way to decide which subjects get research: the owner decides
(`ask`). On a TDD the gate shows "Run the research" and "Skip the research"; on a new PRD the
research starts at creation unless the owner gives a skip reason. Owner ruling 9 asked for a
configurable skip: the owner decides, or an agent judges by a rule (`rule`, designed in
research.md §4.5, not built). The owner now wants a third way: the agent judges first, and the
owner sees the agent's opinion and still chooses ("agent assisted").

## Goals

1. `[agents] research_skip` takes `ask` (default, as today), `rule` or `assisted`.
2. In `rule` and `assisted`, when a document reaches its research step, an agent's check runs by
   itself: for each subject, `research` or `skip`, with one sentence of reason.
3. In `rule`, the research then runs by itself for the `research` subjects; the other subjects
   get a `skipped` claim with the rule's reason.
4. In `assisted`, the portal shows a dialog with the agent's verdicts, ticked as the agent
   suggests; the owner changes what they want and confirms; the research runs for the ticked
   subjects.
5. The owner can always run a skipped subject later (as today: a later research run of a subject
   replaces its `skipped` claim).

## Non-goals

- No change to the `ask` mode, the gate, the research run's sessions, or the subjects.
- No research on a low-level TDD (research.md §4.6 stays).
- The config page (a later, separate feature) is not part of this; the mode is set in
  `meridian.toml` for now.

## Anti-goals

- A check never blocks the owner: if the check fails, the document falls back to the `ask`
  actions ("Run the research", "Skip the research"), with the failure reason shown.
- The rule never skips what code keeps: the subjects `existing` and `decisions` always run when
  they can (local research), and a subject the owner asks for by name always runs (research.md
  §4.5).

## Approaches

- **A. The check is its own short run (chosen by the owner, 2026-12-02).** A run with the verb
  `research-skip` stores its verdicts in the run record. `rule` then starts the research run;
  `assisted` waits for the owner's choice, which starts the research run. Each step stays its own
  component (owner ruling 10); the research run does not change except for one input.
- **B. The check is the first session inside the research run, and the run pauses for the
  owner.** One run, but a run that waits for a human holds the document's run lock, and Meridian
  has no paused run. Not chosen.

This changes one sentence of research.md §4.5: the check is not "the first session" of the
research run but its own run before it.

## The design

**The check run.** Verb `research-skip`, a run verb (a run row, its own profile and limits), of
the agent type `researcher`. Migration: `research-skip` in the `agent_run.verb` CHECK (GUIDELINES
§7: for approval; this spec is the approval request). It reads what the research reads: for a
PRD with no draft, the owner's brief; else the document and its parents (as `research_run`
builds its parent part), and it can search the named sources (the source tools). No web: the
check judges need, not facts. Prompt `research-skip.md` with the rule of research.md §4.5 (the
Compound rule), version and hash as each prompt.

Its output, checked by code (one repair turn, as the research sessions):
`{"verdicts": [{"subject": "<a subject of the type>", "verdict": "research" | "skip",
"reason": "<one sentence>"}]}` — exactly one verdict for each subject that can run (the subjects
that `start_research` would run with these sources; `existing` and `decisions` are left out:
code always runs them). Stored in `usage["research_skip"] = {"verdicts": [...]}` and a result
line, for example "Research suggested: features, domain. Skip suggested: pitfalls (the brief
names no outside service)."

**Which sources (my call, from DEC-0023: runs on a TDD read the sources that `meridian.toml`
names).** An automatic start has no owner choice of sources, so:
- `rule`: the check and the research use every configured source.
- `assisted`: the check uses every configured source; the dialog shows the source boxes
  (the box list the TDD page has today), ticked with every configured source, and the owner
  can untick; the choice body carries `sources`.
- A new PRD: the sources given at creation (`POST /documents`, `sources`) are the ones used,
  in both modes; the check run keeps them in its record (`usage["research_skip"]["sources"]`)
  so that the dialog and the `rule` sequence read them back.
The subjects that "can run" (and so get a verdict) and the always-run subjects follow from
these sources, as `start_research` decides today.

**When it starts (by itself).**
- A new PRD in `rule` or `assisted` mode: `POST /documents` starts the check run (not the
  research run). `skip_research` at creation still works as today (the owner's own skip wins).
- A new TDD in `rule` or `assisted` mode: the start of the TDD (`POST /documents/{id}/child`
  that makes a TDD) starts the check run after the TDD exists.
- A document whose research step is already done (claims or a skip) gets no check.

**`rule` mode.** When the check succeeds, code starts the research run at once (the same
sequence pattern as `_then_draft`), with `subjects` = the `research` verdicts plus the subjects
code always runs, and `skipped` = the `skip` verdicts with their reasons. On a new PRD the draft
follows as today (`_then_draft`). If every verdict is `skip` and no local subject runs, code
records the skip as today's skip does (with the rule's reasons), and the PRD's draft follows.

**`assisted` mode.** When the check succeeds, nothing more starts. The document detail
(`GET /documents/{id}`) gains `research_check`: `{"run_id", "state", "verdicts": [{subject,
verdict, reason}], "always": [subjects code always runs]}` while the research step waits (no
claims, no skip), else null. The portal shows a dialog when `research_check` has verdicts:

> The agent suggests research on features and domain, and to skip pitfalls.
> [x] features — the brief names three comparable products to check
> [x] domain — orders carry personal data
> [ ] pitfalls — skip: the brief names no outside service
> existing — always runs (local)
> Reason for a subject you skip against the agent's advice: [________]
> [Confirm] [Close]

Confirm calls `POST /documents/{id}/research/choice` with `{"subjects": [ticked], "sources":
[ticked sources], "reason": "<text or null>"}`:
- the research run starts for the ticked subjects plus the always-run subjects;
- each unticked subject gets a `skipped` claim: the agent's reason when the agent said skip,
  else the owner's `reason` (required, 400 without it);
- no subject ticked and none always runs: the skip of today, with the owner's `reason` (the
  agent's reasons for the subjects it said to skip).
On a new PRD, the first draft follows by itself after the research or the skip, as in `rule`
mode and as a new PRD does today, unless a blocking research question waits (my call). Close
leaves the dialog; the page keeps the `ask` actions too, so the owner can still run all or
skip all as today.

**The research run's one new input.** `start_research(..., skipped: Mapping[str, str] = {})`:
the subjects in `skipped` get one `skipped` claim each, with that reason, in the same revision
as the research claims (no second write that races the run). A subject in both `subjects` and
`skipped` is a 400.

**Failure.** A failed check run (time cap, no valid output after the repair turn) leaves the
document in the `ask` state: the gate and the actions of today, and the page shows the check's
reason. `rule` mode starts nothing after a failed check.

**What changes.**
- Config (`apps/meridian-cli/.../config.py`): `research_skip` in `[agents]` (`ask` | `rule` |
  `assisted`, default `ask`); `research-skip` in `RUN_VERBS`; its profile and limits as any run
  verb.
- Core: the check run (a component of its own, next to `research_run.py`), its prompt and schema;
  the starts at PRD and TDD creation; the `rule` sequence; `skipped` in `start_research`; the
  choice operation (service + runner).
- Migration `0030-research-skip-verb`.
- API: `research_check` on the detail; `POST /documents/{id}/research/choice`; OpenAPI and
  `api.d.ts` regenerated.
- Web: the dialog on the document page (`page.tsx`), with the house components.
- Docs: research.md (§4.5 sentence, a new section for the modes), RUNBOOK, CHANGELOG, the example
  `meridian.toml`.

## Tests (each through the real path)

- `rule`, new PRD: the check runs, then research for the `research` subjects, `skipped` claims
  for the others, then the draft.
- `rule`, all skip on a PRD with no local subject: a skip is recorded and the draft follows.
- `assisted`, new TDD: the check runs; the detail has `research_check`; no research starts.
- `assisted` choice: ticked subjects researched; unticked with agent `skip` → the agent's
  reason; unticked against the agent's `research` → needs the owner's reason (400 without).
- A failed check: the `ask` actions; `rule` starts nothing.
- `existing` and `decisions` always run in `rule` and `assisted`; the check gives no verdict for
  them.
- `ask` (default): no check runs; behaviour as today.
- The check's output check: a missing subject, an unknown subject, or a second verdict for one
  subject is refused (one repair turn).
- Web: the dialog renders the verdicts ticked as suggested, and Confirm sends the choice (a
  component test).

## Left to the builder

- The actor of a skip that the rule records (the engine actor; the claims carry the rule's
  reasons), and the storage form of a different reason for each skipped subject.
- Where the `skipped` claims go when only Describe runs (no research session stores them).
- No retry action after a failed check (the `ask` actions are the way on); no automatic
  options run after research on a TDD in `rule` mode.

- The exact wording of `research-skip.md` beyond the rule of research.md §4.5.
- The limits of the `research-skip` verb in the example config (propose values; the owner
  confirms them, as for trial limits).
- The dialog's layout within the house components.
