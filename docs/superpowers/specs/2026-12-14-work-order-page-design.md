# The work order page, read only (MERIDIAN-177, dev stage 7a)

Parent: MERIDIAN-157 (owner, 2026-12-14: split, A). The actions (Merge, Add a note, Close the
PR, the steps after the merge) are MERIDIAN-178 (7b), blocked by this ticket.
Spec: `2026-12-09-development-stage-design.md`, Part 3 "The page". Mockups:
`2026-12-09-development-stage/work-order.png` and `work-order-phone.png`.

## Why

The owner merges from Meridian (owner decision 8) and reads one page for each work order before
the merge (goal 6). The page tells the story of the change (the review brief), the order in
which to read it (the guided walk), what the reviewers found and what happened to each finding,
the calls the agent made alone, the gate, and the full audit trail. Without this page, the
owner reads the PR on GitHub with no summary and no history of the findings.

## Goals

1. A page `/projects/[id]/plans/work/[workOrder]` that shows one run of a work order, read
   only, as the mockup shows it, at desktop and phone widths.
2. A review brief and a guided walk for each head that waits on the owner, written by one
   model turn on the reviewer model, labelled with its SHA.
3. The Development column of the Plans page links each run's work order to the page.

## Non-goals

- The actions: "Merge", "Add a note", "Close the PR" (7b). The page has no buttons in 7a.
- "Make a ticket" for a Pre-existing finding (in the mockup, not in Part 3). Recorded as its own
  ticket.
- The Plans page's other Part 3 items that are already built (Start wave, Pause, the status line).
- A history of earlier briefs: the page shows the latest brief only.

## Anti-goals

- A brief for a head that the owner will never see (a head that a fix round will replace).
- A brief turn that does not hold a slot (it would pass the `parallel` limit).
- PR text or repo text that steers the brief: they are data (the prompt already says so).
- A brief that says "safe to merge" (the prompt forbids it; code computes the verdict).
- A token or a secret in the page, the brief or the API answer.

## Approaches (owner, 2026-12-14: "Brief it is")

- **A. A run state `pr_brief`, as `pr_review` (chosen).** The slot taker moves a due run from
  `pr_open` to `pr_brief`, the turn runs, the run goes back to `pr_open` with `brief_sha` set.
  The slot limit, the taker and the restart all work by state, so the turn holds a slot and
  survives a restart with no special case.
- *B. The turn inside the 60 s poll:* holds no slot; can pass the `parallel` limit. Ruled out by
  the spec's slot rule.
- *C. The turn when the page opens:* the owner waits 30–60 s on each new head and no slot holds
  it. Ruled out by the spec's slot rule.

## The brief turn

**When it is due** (one predicate in the store, as `_due_review`):
- the run is `pr_open`, with a `pr_number`;
- the verdict is `passes` or `has_issues`, and `verdict_sha = head_sha`;
- no fix round and no gate-only pass is due for the run (the run waits on the owner, not on the
  agent): the same conditions that make the Plans page show "waits on you";
- `brief_sha IS DISTINCT FROM head_sha`;
- no `failed` event with `detail->>'brief'` on `head_sha` (a failed turn is tried once for each
  head).

Example: the agent pushes round 2, CI goes green, the verdict becomes `has_issues` with one
Important finding open, and `rounds_post` is 5 (the cap): no fix round is due, so the brief is
due for that head. With `rounds_post` at 2, a fix round is due first and no brief is written.

**The taker** (`take_waiting`): order 0 PR review, 1 fix round or gate-only pass, **2 brief**,
3 coded, 4 waiting. `pr_brief` is in `ACTIVE` (it holds a slot). The brief needs no round:
`rounds_post` stays.

**The gate-only clause** of the taker gets `AND detail->>'brief' IS NULL`, as it has for
`pr_review`: a failed brief is not a failed gate-only pass.

**The tag** (`readiness.tag`, my call by the one-meaning rule): `pr_brief` is `work`, "Writing
the review brief". A run whose brief is due but has no slot yet keeps its verdict tag; the page
says "The review brief waits for a slot". (Today the tag shows `you` for each `pr_open` run with
`passes` or `has_issues`, also when a fix round is due; that stays as it is, out of scope.)

**Restart and stop** (`interrupt_runs`): `pr_brief` goes back to `pr_open`, as `pr_review` does;
the next take writes the brief again.

**The turn** (a new step, `PrBrief`, next to `PrReview`):
- Model: the reviewer model of the run (the same rule as the PR review).
- Verb `review-brief`, with the `code-review` limits (as all review sessions since 174).
- System prompt `review-brief-system`; first prompt `review-brief` with: the work order, the
  sources (the clone at the head), the review package (`base_sha..head`), the findings with
  their state and history, the gate events, the design calls (`report.calls`) and the tests
  (`report.tests`).
- Read tools of DEC-0023 at the head, as the lenses have them.
- Output (the fields the prompt names): `overview`, `tests`, `security`, `effort` (1–5),
  `effort_why`, `walk` (list of `{path, group, sentence}`).
- Code checks the walk: each path of the diff stat once; a path not in the stat is dropped; a
  changed file the model left out is added at the end in a group "Other files" with no
  sentence. Each text is cleaned (`clean`, the hide list) before it is stored.
- The head moved during the turn: the brief is stored with the SHA it was written for; it is
  not due again until the new head has its verdict.
- Success: the brief and its SHA are stored, a `brief` event (with the SHA), `pr_brief →
  pr_open`. Failure: a `failed` event `{"brief": true, "reason": ...}` on the head, `pr_brief →
  pr_open`; the page shows "The review brief failed: <reason>". The verdict does not depend on
  the brief.

**Data** (migration 0044): `dev_run.brief jsonb NULL`, `dev_run.brief_sha text NULL`;
`pr_brief` in `dev_run_state_check`. The rollback is refused while a run is in `pr_brief`.

## The page

**Route** `/projects/[id]/plans/work/[workOrder]`. It shows the newest run of the work order (a
run that was started again is the same run; a closed run and a new run: the newest).

**API** `GET /documents/{tdd_id}/development/work/{work_order}` → one `WorkOrderOut` (the house
transport rules: the service holds the rules; `LookupError` → 404). The page finds the TDD id
from the link it came from (the Development column passes it), or from the project's TDDs.

**The sections, in the mockup's order:**
1. **The head:** title and work order id; the verdict tag (the Plans page's tag, the same one
   meaning rule); repo, branch, PR link, head SHA, CI on the head; model as tier start → now
   ("small → standard (Haiku, then Sonnet from round 3)"); rounds before the PR `n of 5` and
   after it `n of 5`; the verdict reasons as a list.
2. **Review brief** "for <sha7>": What changed, Tests, Security, Your effort ("2 of 5: …").
   No brief yet: "The review brief is written when the PR waits on you." A brief for an older
   head: shown, with "for <old sha7>, the head is now <sha7>". Failed: the failure line.
3. **Guided walk:** numbered, by group, each path a link to the PR's file view
   (`<pr_url>/files#diff-<sha256 of path>`), `+added −removed` from the stat, the sentence.
4. **Findings** "n open · m closed": the findings of both stages (`pre_pr` and `pr`); `dropped`
   findings are not shown and not counted (spec anti-goal: a finding without proof does not reach
   the owner; the drop stays in the audit trail). Open = `open`, `disputed`, `dispute_rejected`
   (the existing `FOR_OWNER`). Open first (Important, then Nit), each with severity,
   source, state tag, `path:line`, quote, scenario, and **History** (collapsed; open for the
   first open finding): raised (by, time, SHA), each `fix` event (commit), each `dispute`
   (evidence) and `dispute_answer` (kept or accepted). Events link to a finding by
   `detail.finding`. Closed findings collapsed. Pre-existing as one line each. "Not checked":
   the `unchecked` lines of the latest `review` event, by lens, when there are any.
5. **Design calls the agent made:** `report.calls`.
6. **Gate** "on <sha7>": each step of the latest `gate` event with its result.
7. **Audit trail** (n events): the `dev_event` rows, newest first, collapsed.

The page reads again every 60 s while the run is in an active or polled state (the `POLLED`
rule of the Plans page), and also while the run is `pr_open` and its brief is due (the API gives
`brief_due`), so the brief shows with no reload (my call). The Plans page's rule does not change.

**The house look:** the impeccable skill and a rendered screenshot check at desktop and phone
widths before "done" (MERIDIAN rule for every portal page).

## Security (the real case)

- The brief turn has the read tools only (no shell, no write). It judges nothing, so it does not get the
  tool `run` that the lenses have (MERIDIAN-170).
- Every model text and every event detail is cleaned with the hide list before it is stored;
  the API sends only stored, cleaned text.
- The page renders text as text (no HTML from the model or the repo).

## Tests (through the real path)

- Store: a failed brief does not stop the gate-only pass on that head; the brief predicate (each condition alone, including "a fix round is due → no brief"
  and "a failed brief on this head → not again"); the taker order; `interrupt_runs` puts
  `pr_brief` back; the migration and its refused rollback.
- `PrBrief` with the scripted agent session on a real git repo: the stored brief; the walk check
  (unknown path dropped, missing file added); a failure records the event and goes back to
  `pr_open`; a head that moved during the turn.
- Service: a `passes` run gets one brief per head and holds a slot while it runs.
- API: `WorkOrderOut` for each section; 404 for an unknown work order; the state Literal
  includes `pr_brief` (the existing test that matches `get_args(RunState)`).
- Web: the page's pure helpers (history per finding, the walk links, the tag) in unit tests;
  the rendered check of the page with a recorded answer.
- Live (the owner runs it): the existing live test also writes a brief.

## Left to the builder

- Module and class names, the exact `WorkOrderOut` shape, the web component split.
- How the page finds the TDD id (a query parameter from the Development column is the simple
  way).
- The exact text of the states that have no brief.
- How each audit-trail row reads (one line per event kind, or the cleaned detail).
