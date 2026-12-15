# The work order actions: merge, note, close (MERIDIAN-178, dev stage 7b)

Parent: MERIDIAN-157. Includes MERIDIAN-172 (remove a run's folder at its end).
Spec: `2026-12-09-development-stage-design.md`, Part 3 "Actions" and "The merge". The page it
extends: `2026-12-14-work-order-page-design.md`. Mockups: `2026-12-09-development-stage/`
`work-order-confirm.png` and `work-order-confirm-phone.png`.

## Why

The owner merges from Meridian (owner decision 8). Today the page is read only: the owner merges
on GitHub, then closes the ticket by hand, and each ended run leaves a full clone on the disk.
The agent also has no way to hear the owner: there is no path from "this is not right" to a fix.

## Goals

1. From the page, the owner merges the head that the page showed, and no other head.
2. The owner can overrule findings, missing tests and a failed PR review. Meridian records it.
3. "Add a note" sends the owner's words to the agent, which fixes the same PR.
4. "Close the PR" drops a PR, with a reason on the PR and on the ticket.
5. After a merge or a close, from the page or on GitHub, the same steps run: the ticket, the run
   folder, the next wave.
6. The page says when the work order changed in the plan after the run started (in the parent
   spec, not built in 7a).

7. A conflict and red CI always have a way out from the page (owner, 2026-12-15).

## Non-goals

- A new run after a close (owner, 2026-12-15, B). A PR that is not right gets a note, not a
  close. A PR is closed when the owner does not want it, for example because another PR does the
  work. The ticket stays open until that work is merged; the owner then closes it and the wave
  completes.
- "Make a ticket" for a Pre-existing finding (MERIDIAN-181).
- Deleting the branch after a merge (a GitHub repo setting does it).
- Merge methods other than squash.

## Anti-goals

- A merge of a head the owner did not see.
- A merge that GitHub refused and that changes something in Meridian.
- A merge with red CI or a conflict.
- Two copies of the steps after a merge.
- A run taken by the agent while the owner merges or closes it.

## Approaches (owner, 2026-12-15)

- **A. One end path, the poll's (chosen).** A press changes GitHub, then runs the poll's end step
  for that PR at once. A merge on GitHub reaches the same step within 60 s. A stop of Meridian
  between the merge and the steps is healed by the next poll.
- **B. The press does the steps itself.** The steps exist twice, and a stop in the middle leaves
  an open ticket. Not taken.

## The end step (one component: `PrEnd`)

Input: the run, its PR as GitHub gives it (`state = closed`), its ticket (or none). In order:

1. **The ticket.** Merged: when its status is not `done`, comment "Merged in <PR url>" and
   complete it (GitHub: `state_reason=completed`; Plane: the first state of the `completed` group
   by `sequence`). Closed without a merge: one comment, the state does not change:
   "The PR was closed without a merge: <PR url>. Reason: <reason>. Close this ticket when the work
   is merged in another PR." Without a reason (closed on GitHub), the "Reason" sentence is left
   out. The reason comes from the run's last `close` event.
   A ticket error never stops the end: it goes into the event of step 3 as `ticket_error`, as the
   `pr_opened` event does.
2. **The folder.** `Workspaces.remove(run.id)`.
3. **The state.** `merged` (`merged_by`, `merged_at`) or `closed`, `ended_at`, and the `merged` or
   `closed` event, as today.

The state is last: a stop of Meridian before it leaves the run in `pr_open`, and the next poll runs
the step again. The worst case is a second ticket comment.

The ticket of a run is the made ticket of its work order at its present target; when the work
order is not in the queue now, the newest made ticket of (`plan_id`, `work_order`).

**The next wave.** `poll_once` watches the PRs first, then steps the queues (today: the other way),
so a merge that completes a wave starts the next one in the same poll. After a press, the service
steps the run's queue and fills the slots in the background.

**A run that left the plan** (`stopped` with a `pr_number`): the poll reads its PR only to see its
end, and runs the end step. Nothing else runs for it: no CI read, no verdict, no comment.

## One lock

`meridian serve` is the one process that changes runs (the development lock), so one
`asyncio.Lock` in `DevelopmentService` is enough. It is held by: each call of `take_waiting`, each
poll of one PR, each press ("Merge", "Add a note", "Close the PR"). So the agent never takes a run
that the owner is merging. A press waits at most for the poll of one PR (some seconds). A page read
does not take it.

## Merge

`POST /documents/{id}/development/work/{work_order}/merge` with `{"sha": "<the head the page
showed>", "overrule": bool}`; the answer is the new `WorkOrderOut`.

Under the lock:

1. The newest run of the work order is read. Not `pr_open`: refused (see "When a button is off").
2. **Fresh checks:** one full poll of the PR (head, conflict, CI, findings, verdict). When it finds
   the PR merged or closed, the end step ran: the answer is the view. After another PR of the same
   repo merged, GitHub computes `mergeable` again and first answers `null`: the press then reads
   the PR again every 2 s, at most 5 times, before the verdict is written. Still `null`: the
   verdict is `checking`, as in a poll.
3. The run is read again. Refused when:
   - the head is not `sha`: "The PR changed after you opened this page. Read it again.";
   - the button rule says no (below);
   - the verdict is `has_issues` and `overrule` is false: "The PR has issues now. Read the page
     again."
4. `PUT /repos/{o}/{r}/pulls/{n}/merge` with `sha` and `merge_method: squash`. 409: the text of
   step 3's first case. 405 and 422: GitHub's own message. After any failure (also a lost
   answer), the PR is read once: when it is merged, go on as a success; else refuse with the
   message, and nothing changes in Meridian.
5. The owner's `merge` event on the head: `{"overruled": [finding ids], "reasons": [texts]}`
   (empty for `passes`). Each finding that the verdict counts becomes `overruled`.
6. The end step with the PR read again. An error here is logged, not shown as a refusal: the
   merge is done, and the next poll runs the end step.

**The button rule** (one pure function over the run, used by the view and by step 3): Merge is on
for a `pr_open` run whose verdict is for its head and is `passes`, or is `has_issues` with reasons
of the kinds `findings`, `tests` and `review` only. `review` ("The PR review failed: …") is my
call: it came with MERIDIAN-174, Meridian does not review the same head again, and without it such
a PR could never merge from the page. In a repo with no CI, a counted `gate:check` finding (the repo's
check command or one of the plan failed) is a reason of the kind `ci`, not `findings`: Merge is off, and
"Fix the checks" gives the agent each counted `gate:*` finding, also one from before the PR.

**When a button is off,** the page shows it disabled with its reason:

| Run | Merge | Add a note | Close the PR |
|---|---|---|---|
| `pr_open`, `passes` | on | on | on |
| `pr_open`, `has_issues`, can be overruled | on, asks first | on | on |
| `pr_open`, red CI or a conflict | the texts of "A conflict or red CI" | on | on |
| `pr_open`, `checking` or a verdict for an older head | "Meridian checks this head now." | on | on |
| `fixing` (after the PR), `pr_review`, `pr_brief` | "The agent works on this PR now." | on | "The agent works on this PR now." |
| `stopped` with a PR (left the plan) | "The work order left the plan." | off, same reason | on |
| no PR, `merged`, `closed` | the three buttons are not shown | | |

With `passes`, one press merges. With `has_issues`, the page asks in place first, as the mockup:

```
┌──────────────────────────────────────────────────────────┐
│ Merge with 2 open Important findings?                    │
│ • 2 Important findings are not closed                    │
│ Meridian records this as overruled by you, then merges   │
│ head 9c2e41b of PR #57 with a squash and closes ticket   │
│ #42. The next wave starts when this wave is complete.    │
│ [Merge]  [Cancel]                                        │
└──────────────────────────────────────────────────────────┘
```

The title counts the findings when they are the only reason ("Merge with 1 open Important
finding?"), else it is "Merge with these issues?". The reasons of the verdict are listed. The ticket
part is left out when there is no ticket. My call: the mockup names the next work order ("starts
WO-BIL-01"); with a wave as a barrier that is true only for the last merge of a wave, so the page
says the rule.

## Add a note

`POST …/work/{work_order}/note` with `{"text": "…"}` (1 to 4000 characters after trimming).

- The note is a finding: source `owner`, severity `important`, stage `pr`, `scenario` = the text,
  no path, `round` = the run's `rounds_post`, raised on the head, with its `finding` event by the
  owner's actor. It is shown with the findings as "Important · owner".
- For a `pr_open` run, one poll of the PR then runs in the background: the verdict becomes
  `has_issues`, and the taker can start the round. Otherwise the poll after the present step does
  it.
- **After the cap.** A note asks for one round: it sets `dev_run.asked` (migration 0045). An asked
  run with `has_issues` on its head is due also at the cap, and the taker clears `asked` as it takes
  the run. So one ask gives at most one round past the cap, and that round takes each open finding. A
  round that the owner's own push or a restart ended does not use up the ask: the run is asked again.
  It counts in `rounds_post` (the page shows "after it 6 of 5"); the agent's prompt gets the round
  as its own limit ("round 6 of 6").
- **The end of a note.** The scoped re-review of a round also gets the open notes, so "addressed"
  closes a note as `fixed`. Today it takes only the reviewers' findings. A dispute of a note goes
  to the owner (`disputed`), not to a reviewer; the owner reads the evidence, then merges or
  writes a new note.

In place, under the buttons:

```
What must change?
[                                                    ]
The agent fixes this in the same PR.
[Add the note]  [Cancel]
```

## A conflict or red CI

Already built (MERIDIAN-155 and 173): each poll merges the base into a branch in conflict; with
conflicting files it raises a finding of source `conflict`. Each failed CI job on the head is a
finding of source `ci`, with the end of its log. A fix round gives them to the agent: it resolves
the half-done merge, or fixes the code, and Meridian pushes. Three cases have no way out today:

1. **A conflict on a head with no CI run (MERIDIAN-182).** GitHub does not run `pull_request`
   workflows while the PR has a conflict (GitHub docs, "Events that trigger workflows"). A new head
   that is in conflict then has no CI run, the verdict waits for CI without end (`checking`), and
   no round starts. Fix in `decide`: a PR that cannot merge (`mergeable` is false) does not wait
   for CI: the verdict is `has_issues` with the reason "The PR cannot be merged (dirty)", so the
   round starts. CI runs after the conflict is resolved and pushed.
2. **The agent did not fix it**: the rounds are at the cap, or it disputed the finding ("this job
   fails on `main` too"). The page then shows one more button, first in the row:

   | Cause | Button |
   |---|---|
   | a conflict (also when CI is red) | "Resolve the conflict" |
   | red CI | "Fix the CI" |
   | a repo with no CI: the gate has not passed on the head | "Fix the checks" |

   `POST …/work/{work_order}/retry` asks for one round as a note does (`asked`), with an `again`
   event by the owner, and it can be pressed again. Each `disputed` finding of source `conflict`,
   `ci` or (only in a repo with no CI) `gate:*` becomes `open` again in stage `pr`, so the round merges the base and gives the agent the files
   and the logs. It adds no finding of its own: a reviewer cannot see that CI is green, so such a
   finding would stay open after a good round. The server decides the button and its label.
3. **CI green again after a dispute.** A failure that the code did not cause: the owner runs the job
   again on GitHub, and it passes. Today only an `open` finding is then `fixed`; a `disputed` one
   stays and keeps the PR from "passes". Fix: when CI is green, or the PR can merge, a `disputed`
   finding of source `ci` or `conflict` is `fixed` too.

The owner can also fix the branch by hand and push: the poll takes the new head (built).

The reason at "Merge": while a round for it is due or goes, "The agent resolves the conflict first."
or "The agent fixes the CI first." (the button is not shown); else "The agent did not resolve the
conflict. Resolve it first." or "The agent did not fix the CI. Fix it first."

## Close the PR

`POST …/work/{work_order}/close` with `{"reason": "…"}` (1 to 1000 characters after trimming).
Under the lock:

1. The run is read; refused when the button is off.
2. The PR is read. When it is closed or merged already, the end step runs and the answer is the
   view.
3. A PR comment "Closed in Meridian: <reason>", then `PATCH /pulls/{n}` with `state: closed`. After
   a failure the PR is read once: closed and not merged goes on; else a refusal with the message.
4. The owner's `close` event with `{"reason": …}`, then the end step.

The panel says: "The ticket stays open. Close it when the work is merged in another PR: the next
wave waits for it." The tag of a `closed` run on the Plans page gets the line "the wave waits for
its ticket".

## The page read

`WorkOrderOut` gets: `merge`, `note`, `close` (each a button with `on` and `why`, or null when not
shown), `ticket` (number and url, or null), `ticket_error` (of the `merged` or `closed` event, or
null), and `changed` (the number of the
plan's latest ratified revision when this work order's own item differs from the run's revision,
else null: "The work order changed (plan revision 4)."). The ticket service already compares an
item between two revisions; the same comparison is used.

The text of a ticket error: after a merge "The ticket was not closed: <error>. Close it by hand.";
after a close "The ticket did not get the comment: <error>. Close the ticket when the work is
merged in another PR."

The page reads again every 60 s until the run is `merged` or `closed` (today: not in `pr_open`
without a due brief), because a note, a verdict or a merge on GitHub changes it in the background.

The overruled findings show "overruled" (the tag exists) with the `merge` event in their history.

## Errors

A refusal is `DevelopmentRefused` → 409 with its text, as the other presses. A `TrackerError` from
GitHub in a press becomes a refusal with its own text, which never holds the token. The page shows
the text in an alert at the buttons and keeps what the owner typed.

## Tests (through the real path, test first)

- A fake GitHub over HTTP for the new calls: merge (200, 405, 409, 422, a lost answer with the PR
  merged and with it open), close; the ticket calls for GitHub and Plane.
- The end step: merged and closed; with no ticket; with a ticket already done; with a ticket error;
  a stop before the state change, then a second run of the step.
- Merge: each refusal; a moved head; CI that turned red after the page read; `overrule` false with
  issues; `mergeable` null at first and
  then true; the overruled rows and the event; the taker cannot take the run during the press; the
  last merge of a wave starts the next wave; a paused queue starts nothing.
- The same end for a merge and a close done on GitHub, also for a `stopped` run with a PR.
- Notes: a note on a `passes` PR starts a round; a note at the cap gives one round and not two; the
  re-review closes it; a dispute of it goes to the owner.
- A conflict: a conflicted head with no CI run starts a round (a red test of today's `checking`
  first); at the cap, "Resolve the conflict" gives one round that merges the base.
- Red CI: at the cap and after a dispute, "Fix the CI" gives one round with the job's log; a job
  green after a re-run closes its disputed finding; the same for the gate of a repo with no CI.
- The page: each row of the button table, the question, the two forms, a refusal that keeps the
  text; screenshots at 1280 px and 390 px against the mockups.
- Live, not in CI: merge, close and the two refusals on `ianynchen/meridian-live-test`.

## Documents

RUNBOOK: how to merge, when to add a note and when to close, the rule "close the ticket when the
work is merged", the folder is removed at the end. ARCHITECTURE: the end step and the lock. The
parent spec: "(merge, or close and start again)" becomes "(merge, add a note, or close)", and its
"a merge on GitHub without a closed ticket is not seen" goes out of the known issues.

## Known issues (low probability, recorded)

- A closed PR of a work order with no ticket (its host has no tracker): nothing can complete its
  wave.
- A ticket that could not be updated is not tried again: the page says it, the owner closes it.

## Left to the builder

Module and field names, the exact layout within the house look, how the poll reports an ended PR to
the press.
