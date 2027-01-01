# The code review against the decisions (MERIDIAN-223)

It applies "The code review against decisions (piece 5)" of
`2026-12-20-systems-modules-decisions-design.md` and records the owner's decisions of 2026-12-23.
The mockups 5 (the page of a decision) and 8 (a work order) of that design are the reference for
the UI.

## Intent

A promoted decision is a rule that a person approved. Code that does not obey it must not reach
the main branch without a trace: the code is fixed, the decision is changed, or the exception is
written on the decision with a reason.

Today the coding run reads the decisions of its module (MERIDIAN-222), but no review checks the
result. The pull request review checks only the decisions that the work order names in `follows`.

Example: the decision is "All remote calls retry 3 times with backoff". The change calls the store
once at `store.py:88` and stops at the first failure. No review reports it today.

## The owner's decisions (2026-12-23)

1. **The coding agent acts first; the person gets what is left.** A `not obeyed` finding goes into
   the fix rounds. The agent fixes the code or disputes the finding. Only the person can permit an
   exception.
2. **"Change this decision" is built here**: a form on the page of a promoted decision. The new
   decision goes into force at once, in one transaction with its relation to the old one.
3. **The check is its own step with its own agent session.** It runs with the first review, again
   at the pull request review when the code changed, and again when a decision of an open finding
   changed.

Confirmed with decision 3: a deferral is for one difference, not for a module; the coding run reads
the open deferrals; a changed decision causes a new check at once.

## Not in this work

- "New decision" with no relation to an old one, "applies to everything", and who reads a decision:
  MERIDIAN-239.
- A new check of ratified documents after a promotion: MERIDIAN-243.
- A check of code that no work order changes.

## The check

**Input:** the work order's brief, the change (the review package), a list of decisions, the open
deferrals of the repository for those decisions, and the run's earlier decision findings that are not
`fixed`, each with its id. The list shows which of its decisions supplement each other or replace a
part of each other, because they are read together. Only decisions in the list count: a supplement
that does not apply to this work order gives it no exception. A relation of a decision that was
replaced holds for its replacement (read time, as for a deferral).

**Output:** one result for each decision of the list, with a one-line note.

| Result | Meaning | Also gives |
|---|---|---|
| `obeyed` | the change touches what the decision is about, and obeys it | `path:line` |
| `not_obeyed` | the change makes or worsens a difference | one difference for each cause: `path:line`, the quote of that line, what the code does |
| `not_touched` | the change is not about it | |

A difference that is the same as an open deferral or an earlier finding names its id. Code raises no
new finding for it. So a refused exception stays refused when the agent rewrites the line, and a
dispute that the reviewer accepted does not come back. A difference in code that the change does not touch is not a result of this check.

**One prompt, three sizes of list.** The same component does all checks; only the list differs:

| When | List |
|---|---|
| In the first review, at the same time as today's reviewer | all decisions of the work order (`RunDecisions.for_work_order`) |
| In the pull request review, with the lenses, when the head is not the head of the last full check | the same, read again |
| After a fix round that answered `fixed` for a decision finding | the decisions of those findings |
| When a decision of an unsettled finding changed | the new state of those decisions |

With an empty list no session starts, and the page says that no decision applies.

**What code does with the output.** A missing result, a quote that does not match its line, and an
earlier finding with no answer are asked for once more. (Since MERIDIAN-296, a wrong line number is
corrected when exactly one line of the file has the quote.) After that the decision is `not_checked`: the
page shows it, and it does not hold the merge. Each new difference is a finding with source
`decision`, severity `important`, and the decision's id in its detail. An earlier finding is `fixed`
only when the check says so for its id; `not_checked` never closes a finding.

A check with no answer ends as today's reviewer (before the PR) or a lens (at the PR) does.

## From a finding to its end

1. **The agent acts.** Before the PR and after it, the finding is due for a fix round as each
   Important finding is, with the same cap. The fix prompt gets one rule for this source: fix the
   code; when the case must be an exception, dispute and say why; do not decide it.
2. **A dispute.** The reviewer answers it one time, as today, with one more rule: it accepts only
   when the code does obey the decision or the decision is not about that code. "This case must be
   an exception" is always kept, and so waits for the person. The reviewer gets the decision's text.
3. **It waits for the person** when the agent disputed it and the reviewer kept it, or when the
   rounds are used. The person acts on the open PR, in the section "Decisions" of the work order
   page:

| Act | What happens |
|---|---|
| Send back to the coding run | the finding is open again and one round is asked for, also past the cap (as "Fix the CI" today). The agent sees that the person refused the exception and may not dispute it again. |
| Change the decision | opens the page of the decision with its form "Change this decision" open. |
| Defer with a reason | the finding is `deferred` (a new, settled state) and a deferral is stored, in one transaction. |

**The merge.** An unsettled decision finding turns "Merge" off, with the reason "The change does not
obey 1 decision. Close it first." "Merge" with open issues does not overrule it. This follows from
the design of 2026-12-20: a finding of this kind is closed in one of the three ways. A person can
still merge on GitHub, where the commit status shows the failure; the page then keeps the finding as
it is.

## When a decision changes

One place finds this: the poll of the open pull requests. For each unsettled decision finding it
compares the state of the decision now with the state that the finding was checked against (its id
in force, and the decisions that supplement it or replace a part of it). It does not matter which
act made the change: the new form, a promotion with "replaces", "Change what it applies to" or
"Discard". So the pages of the decisions know nothing about work orders. The change form also asks
for one poll, so the person does not wait for the next one.

- The decision is discarded, or it no longer applies to the work order: code closes the finding. No
  agent session.
- Else the check runs for that decision. Obeyed: the finding is `fixed`. Not obeyed: the finding
  keeps its state and takes the id and the text of the decision in force.
- The check gives no answer: the finding stays, the page says why, and shows "Check again". The state
  that was tried is stored, so the poll does not start the same check again.

This check is a step of the run on an open PR, as the PR review and the brief are: it takes a slot
and goes back to `pr_open` at each end.

## The deferral

Stored in Meridian (a new table): the decision, the repository, the module (empty when
none resolves), the place (`path`, line, quote), what the code does, the reason, the work order with its
run, the date, and the date when a person closed it.

- **Who reads it:** the check, and the coding run and its fix rounds, both by repository. The brief of
  the coding run shows them under "Decisions in force" as "Known exceptions", with the rule: leave
  this code as it is. A fix round resumes its session with no new brief, so the fix prompt carries
  the decision's text and the deferrals that are new.
- **The key is the repository, not the module** (my call; the design of 2026-12-20 said module). A
  work order of one module can change a file of another module. The page still shows the module.
- **"The same difference"** is judged by the agent, from the place, the quote and the text. A line
  number moves; a new call with the same fault in another place is a new difference.
- **After a replaced decision** the deferral follows "replaced by" at read time to the decision in
  force (settled on 2026-12-20). A deferral of a decision that is out of force is not read.
- **A deferral of a closed PR** is not read: its code never reached the main branch.
- **Close** on the page of the decision ends it. The next check that touches the code reports it.

## "Change this decision"

A form on the page of a promoted decision in force, next to "Change what it applies to":

- the new text: the decision, its context and its reasoning, filled in from the old one
- the relation: "replaces" (default), "replaces a part" (then the part), "supplements"
- applies to and domain, filled in from the old one

For "replaces a part" and "supplements" the three texts start empty, because the new decision says
only what is new. One `record_long_term` call makes the decision and its relation. The checks and
refusals are those of the promotion form and of the scope form (at least one system or module; the
decision is still in force; the text is not the same). The options and the document of the old
decision are not copied: a person wrote this one, and "Replaces" leads to the old one. After it the
browser opens the page of the new decision.

## The pages

- **Work order, section "Decisions"** (mockup 8): the count of the decisions that were checked; each
  unsettled finding with the decision, what it applies to, the place, what the code does, the agent's
  dispute and the reviewer's answer, and the three acts (one form open at a time); a table of the
  decisions that the change touches with `obeyed`, `not obeyed`, `deferred` or `not checked`; one
  muted line with the number of the others. A decision finding shows here and not in the list of
  findings. While a round is due or runs, the acts are off with the reason.
- **Decision, section "Code that does not obey it"** (mockup 5): module, place with its work order,
  the reason, the date, "Close". Hidden when there is none.
- The PR body and the PR comment count these findings as they count the others.

## Approaches

- **A. Its own step (chosen by the owner).** One job for each agent; the same check runs again
  alone. Cost: one more session for each work order, and one more when the code changed before the PR
  review.
- **B. A third job of the first review.** No extra session. Not chosen: that review gets three jobs,
  and the check after a changed decision needs its own prompt anyway.
- **C. A sixth lens of the pull request review.** Not chosen: a miss is found only after the PR is
  open, so each fix needs a push and a CI run.

## Parts (each with one job)

- `DecisionCheck`: asks the agent and gives typed results. It writes nothing.
- `DecisionFindings`: turns results into findings and closes them. It knows no agent.
- `Deferrals`: stores, reads by repository, resolves "replaced by", closes.
- `DecisionChanges`: says which unsettled findings have a changed decision (no agent, no write).
- `PrDecisions`: the step on an open PR, as `PrReview` and `PrBrief`.
- `DecisionReviser` in `application/decisions`: the change form's one Binnacle call.

The three users of the check (the loop before the PR, the PR review, the fix round) call these parts;
none has its own copy of a rule.

## Facts of today's code that the plan must handle

- Before the PR, a finding answered `fixed` whose source is not `reviewer` waits for a check of code
  (`loop.py`, `_waiting`). The decision check must take it out, or it gets no more rounds.
- After the PR, a round takes only findings of stage `pr`. "Send back" sets the stage, as `retry` does.
- The store's rule for a due gate-only pass reads each `failed` event with no known key as its own
  failure. The key of the new step goes there.
- `actions.py` calls each reason that cannot be overruled a CI failure. The new reason needs its case.
- A dispute goes to the reviewer only for the sources `reviewer` and red proof. `decision` is added.

## Known and not solved here (MERIDIAN-230)

- The PR review runs once for each run. A later fix round for another cause (for example a red CI) can
  break a decision, and no full check reads it. The probability is low: the same agent has the
  decisions in its brief.
- A person merges on GitHub with an unsettled finding.

## Left to the builder

The names of routes, columns and prompt files; how the results are stored for the page; the split of
the work order page into components; the exact words of the prompts.

## Checks

- Through the real path with the scripted agent: a miss that the agent fixes; an exception that waits
  for the person; each of the three acts to its end; Merge is off until then.
- A deferred difference is not a finding in a later work order of the repository; a second place is.
- The brief of a later coding run holds the deferral.
- A replaced, a supplemented, a discarded and a re-scoped decision each lead to the stated end.
- The check does not run for an empty list, and does not run again at the PR review on the same head.
- Both pages in a rendered screenshot check, wide and narrow.
- Not covered by tests: how well a real agent judges. That needs a trial.
