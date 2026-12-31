# Problems outside the task (MERIDIAN-296, MERIDIAN-181)

Status: draft, waits for the owner's approval.

## Intent

An agent builds "cancel a booking" and sees that `billing/invoice.py:88` rounds the tax before the sum. That is a real defect, but
not its task. Today the coding agent has no place to report it, so the owner does not hear about it. A reviewer can report such a
defect as "Pre-existing", but the owner can do nothing with it on the page.

With this change, both kinds are in one list on the work order page. For each problem the owner presses "Make ticket" or "Drop".

**Goals**

- A real defect that an agent sees outside its task reaches the owner, with file, line, defect and effect.
- One press makes a ticket in the tracker of the repo.
- A problem that the owner decided does not come back.

**Not goals**

- No agent corrects these problems. No ticket is made without the owner's press.
- No search for problems: the agent reports only what it sees during its task.
- No page for all problems of a repo: the tracker is that list.
- No opinions about style, names or structure.

**What would make it a failure:** noise. If most entries are not real defects, the owner stops reading the list.

## Decisions of the owner (2026-12-31)

1. The full version: the report of the agent, the list, both buttons, the reviewer's findings (181) and the measure.
2. One list on the work order page (approach A).

## Approaches

| | How | Trade-off |
|---|---|---|
| **A (chosen)** | The agent's problem is a `pre_existing` finding of the run, in the list that the reviewer's findings use | One list and one pair of buttons for both tickets; the rules that keep it out of the fix rounds and the verdict exist. The owner sees one work order at a time |
| B | A table and a page for each repo | All open problems of a repo in one place; the findings of the reviewer are copied, and the owner has one more page to check |

## How it works

### 1. The report

The report of the first session of a run gets the field `outside_problems`, a list that can be empty. It is in the report of the
coding agent and of the test agent of an integration run. Each entry has `path`, `line`, `quote` (the text of the line), `problem`
and `effect`. A fix round has no such field.

The prompt says: report a defect that you see in code that your task does not change. Give the wrong result that it causes. Do not
search for problems, and do not correct them. Do not report style, names, missing tests or structure. Give at most three, the most
serious first. An empty list is a good answer.

### 2. The checks

Code checks each entry when the report is accepted. An entry is removed when:

- the file or the line does not exist at the head, or the quote is not the text of that line (the present `check_quotes`);
- the text of the line is not in the file at the base commit: the agent wrote the line itself, so it is not a problem outside the
  task;
- the run has the same problem already, or the owner decided it before (part 3).

After the checks, a run keeps at most three problems from its agents, also after "Start again". A bad entry never causes a repair
turn and never stops the run. A removed entry is stored as a `dropped` finding with the reason, as for a reviewer, and the page does
not show it.

A kept entry is stored as a finding: severity `pre_existing`, source `coder`, `problem` as its scenario and `effect` as its reason.
The entries leave the report before it is stored, so there is one copy. The reviewer before the PR gets them with the other known
findings, so it does not report them again.

### 3. The same problem

Two findings are the same problem when these are equal: the repo, the file, and the text of the line without the spaces at its ends.
A finding with no quote uses the first line of its scenario, as `finding_key` does. A line that moves keeps its problem.

The owner's decision belongs to the problem, not to the finding. One new table, `outside_problem`, has one row for each problem that
got a press:

| Column | Content |
|---|---|
| `key` (primary key) | SHA-256 of repo, file and line text; also the key line of the ticket |
| `repo_id`, `path`, `quote` | The problem |
| `run_id`, `finding_id` | Where the last press was |
| `state` | `pending`, `failed`, `ticket` or `dropped` |
| `target`, `external_id`, `number`, `url`, `error` | The ticket |
| `actor`, `decided_at` | Who pressed, and when |

A problem in the state `ticket` or `dropped` is **decided**. On the work order where the press was, the page shows the result. All
other work orders do not show the problem, and the text of a later pull request does not contain it. This applies to findings of the
agent, the reviewers and the gate, as it is read from the table and not copied to the findings.

### 4. The page

The part "Pre-existing" becomes "Problems outside this task":

```
Problems outside this task (2)
  billing/invoice.py:88   Tax is rounded before the sum.
  The total can be wrong by some cents. Seen by the coding agent.
                                             [Make ticket] [Drop]
  auth/session.py:41      An expired session is accepted.
  Seen by the reviewer.                      Ticket #214
  > Dropped (1)
```

- The number in the title counts the problems that have no decision.
- "Dropped" is closed at first. A dropped problem there still has "Make ticket", for a wrong press.
- The buttons work in each state of the run, also after the merge.
- Without an issues link, "Make ticket" is off and the reason is below the list, for example "no issues link for billing".
- The problems do not count in the open findings, the verdict, the merge button or the start of the next work order.

### 5. "Make ticket"

1. The target is the issues link of the repo of the run, else that of its system, by the rules that the tickets of work orders use.
   This is also so for an integration run, as the problem is in a repo.
2. The row is written as `pending` before the call. Then Meridian looks for a ticket with the key, and makes one only when there is
   none. So a lost reply does not give two tickets.
3. An error of the tracker gives `failed` with its one-line text. The page shows it, and the button stays on.

One press at a time: a second press on the same problem waits, and then gets the ticket of the first.

The title is the file name and the first line of the problem, cut at 120 characters. The body has the problem, the effect, the file and the line
with its text, the commit, the title of the work order with its link in Meridian, and the key line. Agent text goes through the same
cleaning as the text of a pull request, so it cannot notify a person or hide text.

"Drop" writes the row as `dropped`. No reason is asked. Each press also writes an event in the audit trail of the run.

### 6. The measure

A counter `meridian.outside_problems` with the result `reported`, `ticket` or `dropped`, and the source `coder`, `reviewer` or `gate`.
No path or text goes out. One new Grafana panel shows the three results. A large part "dropped" for the source `coder` means that
the prompt gives noise.

## Components

| Part | One responsibility |
|---|---|
| `development/outsidereport.py` | The checks of part 2: from the report to kept and removed findings |
| `development/outsideproblems.py` | The key, the presses, and the decision of each problem for the page and the pull request |
| `development/outside_metrics.py` | The counter |
| `tickets/service.py` | Gives the target of a repo; the rule stays in one place |
| Store, migration 0062 | The table |
| API | `POST …/work/{work_order}/problems/{finding_id}/ticket` and `…/drop`; both return the page |
| Web | The list and the buttons |

## Tests

- Unit: each check of part 2, the key, the target, the text of the ticket.
- Integration with PostgreSQL and a fake tracker: both presses, a failed call and a second press, a lost reply, a decision on one work
  order that hides the problem on another, two presses at the same time, a merged run.
- The problems start no fix round and do not change the verdict.
- Web: the list, the states of the buttons, the failed press; a look at the rendered page.
- One live run of the coding agent in a small repo with one planted defect beside the task and some ugly but correct code. Good: the
  defect is reported or the list is empty, and the ugly code is not reported.

## Known limits

- A different defect on the same line as a decided problem is not shown.
- A problem whose ticket was closed does not come back when its line has the same text again.
- A new run of a work order replaces the old one on the page, so undecided problems of the old run are not visible there.

## Left to the builder

Names inside the components, the layout details of the list (through impeccable), and the wording of the prompt within part 1.
