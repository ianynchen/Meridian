# The decision check (MERIDIAN-223)

Spec: `docs/superpowers/specs/2026-12-23-review-decisions-design.md`. The parts and the run state are
in `docs/ARCHITECTURE.md` (the development loop, "The check against the decisions"). The steps for
the owner are in `docs/RUNBOOK.md`. The page of a decision and "Change this decision" are in
`docs/components/decisions-pages.md`, section 10.

## What it does

A promoted decision in force is a rule that a person approved. The check judges the change of a work
order against the decisions for code that apply to it (a decision for design only is not in the list,
MERIDIAN-239). Code that does not obey a decision gets a finding. The
finding ends in one of three ways: the agent fixes the code, a person changes the decision, or a person
defers the finding with a reason.

Example: the decision is "All remote calls retry 3 times with backoff". The change calls the store once
at `store.py:88`. The check gives a finding with that place and what the code does.

## The parts

Each part has one job.

| Part | File (`application/development/` unless stated) | Job |
|---|---|---|
| `DecisionCheck` | `decisioncheck.py` | Asks one agent session. Gives one result for each decision. Writes nothing. |
| `DecisionFindings` | `decisionfindings.py` | Turns results into findings, and closes them. Knows no agent. |
| `DecisionStep` | `decisionstep.py` | Gathers the decisions, the links, the earlier findings and the open deferrals. Asks `DecisionCheck`. Gives the answer to `DecisionFindings`. |
| `DecisionChanges` | `decisionchanges.py` | Says which unsettled findings have a changed decision. No agent, no write. |
| `PrDecisions` | `prdecisions.py` | The step on an open PR (run state `pr_decisions`). |
| `DecisionSection` | `decisionview.py` | The section "Decisions" of the work order page. No write. |
| `Deferrals` | `application/decisions/deferrals.py` | Stores, reads by repository, follows "replaced by", closes. |
| `DecisionReviser` | `application/decisions/revise.py` | The one Binnacle call of "Change this decision". |

## The results and the states

For each decision of the list, the check gives one result.

| Result | Meaning |
|---|---|
| `obeyed` | The change is about the decision, and obeys it. |
| `not_obeyed` | The change makes or worsens a difference. Each difference has `path:line`, the quote of that line, and what the code does. |
| `not_touched` | The change is not about the decision. |
| `deferred` | Code sets it, not the agent: each difference that is left is one that an open deferral permits, or one that a person deferred after the check. The page shows it. It gives no finding. |
| `not_checked` | Code sets it, not the agent: the agent gave no answer, or its quote does not match (a wrong line number is corrected when exactly one line of the file has the quote), also after one more ask. The page shows it. It holds no merge and closes no finding. |

A difference that is the same as an open deferral or an earlier finding names its id, so code raises
no new finding for it.

A finding has the source `decision` and the severity `important`. Its states are the states of other
findings, and one more, `deferred` (settled: a person permitted this one difference). A finding is
`fixed` only when the check says so for its id, or when its decision is discarded or does not apply to
the work order now. A decision that becomes "design only" does not apply now, so its finding closes.

## The four moments

The same check runs each time. Only the list of decisions is different. "All decisions of the work
order" are those that `RunDecisions.for_work_order` gives: the decisions for code, or for design and
code, in its scope (`docs/components/decisions-pages.md`, section 9).

| Moment | List |
|---|---|
| The first review, at the same time as the reviewer; and alone after "Start again" on a new head | All decisions of the work order. |
| The PR review, with the lenses, when its head is not `decisions_sha` | All decisions of the work order. |
| A fix round that answered `fixed` for a decision finding | The decisions of those findings, and those that links join to them. |
| A decision of an unsettled finding changed (`DecisionChanges`, at each poll) | The new state of those decisions. |

With no decision, no session starts. A full check then writes its `decision_check` event with zero
results, so the page says "No decision applies to this module." With no Binnacle there is no check, no
event and no section on the page. A check that gives no answer is a `failed` event. A person can ask
for it again ("Check again"). The poll does not start it again for the same state.

`failed_check` (`decisionview.py`) is the one place that says that the last check on the head gave no
answer. It says so in two cases:

- The `failed` event has `detail.decisions`. The PR review sets it also when a lens fails before the full
  check ends.
- The `decision_check` event names an unsettled finding in `detail.unanswered` (finding id to reason): its
  decision was `not_checked`, or the check gave no verdict on the finding.

When the check of a fix round leaves such a finding, the push of that round asks for one more check
(`check_asked`). That check runs before another round. If it also gives no answer, the finding is due
for a round again, under the cap.

## The finding, from its start to its end

1. The agent gets the finding in a fix round, with the cap of other Important findings. It fixes the
   code, or it disputes the finding with evidence.
2. The reviewer answers a dispute one time. It accepts only when the code obeys the decision, or the
   decision is not about that code. "This case must be an exception" is always kept.
3. The finding then waits for the person. The three acts are in the section "Decisions" of the work
   order page: "Send back" (one more round, and the agent may not dispute it), "Change the decision"
   (opens `?change=1` on the decision), and "Defer" (a reason of at most 1000 characters).
4. "Merge" is off while a decision finding is unsettled. "Merge" with open issues does not overrule it.

## The deferral

A deferral is for one difference, not for a module. It is stored by repository: the decision, the
place (`path`, line, quote), what the code does, the reason, the work order and its run, the date, and
the date of its closing. It stays when its repository is removed (the module is then empty). The check
and the coding run read it (the brief shows it as "Known exceptions"). A deferral follows "replaced by" to the decision in force. A deferral of a decision that
is out of force, or of a closed PR, is not read. "Close" on the page of the decision ends it: the next
check that touches the code reports the difference as a new finding.

## Not solved here

- The PR review runs one time for each run. A later fix round for another cause can break a decision,
  and no full check reads it (MERIDIAN-230).
- A person can merge on GitHub with an unsettled finding. The page keeps the finding as it is.
