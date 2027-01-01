# Problems outside the task (MERIDIAN-296, MERIDIAN-181)

Status: approved by the owner, 2026-12-31.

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
| **A (chosen)** | The agent's problem is a `pre_existing` finding of the run, in the list that the reviewer's findings use | One list and one pair of buttons for both tickets; the fix rounds and the verdict leave such findings out already. The owner sees one work order at a time |
| B | A table and a page for each repo | All open problems of a repo in one place; the findings of the reviewer are copied, and the owner has one more page to check |

## How it works

### 1. The report

The report of the first session of a run gets the field `outside_problems`, a list that can be empty. It is in the report of the
coding agent and of the test agent of an integration run. Each entry has `path`, `line`, `quote` (the text of the line), `problem`
and `effect`. A fix round has no such field.

The prompt says: report a defect that you see in code that your task does not change. Give the wrong result that it causes. Do not
search for problems, and do not correct them. Do not report style, names, missing tests or structure. Give at most three, the most
serious first. Before its answer, the agent thinks back to the code that it read. When it noticed no such defect, the list is
empty.

### 2. The checks

Code checks each entry when the report is accepted. An entry is removed when:

- the file or the line does not exist at the head, or the quote is not the text of that line (the present `check_quotes`).
  When the quote is the text of exactly one line of that file, the entry stays with the number of that line: a model counts
  lines badly, and the quote is the stronger evidence;
- the change of the run added the line (the diff from the base to the head, with the present `parse_diff`): the agent wrote it, so it
  is not a problem outside the task;
- the run has the same problem already, or the owner decided it before (part 3).

After the checks, a run keeps at most three problems from its agents, also after "Start again". A bad entry never causes a repair
turn and never stops the run. A removed entry is stored as a `dropped` finding with the reason, as for a reviewer, and the page does
not show it.

A kept entry is stored as a finding: severity `pre_existing`, source `coder`, `problem` as its scenario and `effect` as its reason.
The entries leave the report before it is stored, so there is one copy. The first full review before the PR gets them with the other
known findings. The other reviews do not; part 3 joins what they report again.

**A defect of today that this change corrects:** after "Start again", the coding agent gets each open finding in its brief, with the
order to fix it. That includes the pre-existing ones (`coding.py`, `_left`). From now on `_left` leaves them out, for both agents of
an integration run too.

### 3. The same problem

Two findings are the same problem when these are equal: the repo, the file, and the text of the line without the spaces at its ends.
A finding with no quote uses the first line of its scenario, as `finding_key` does. A line that moves keeps its problem.

A finding of the dependency audit has no file and no line. Its problem is the repo, the package and the id of the advisory, without
the versions. So a new release of the package does not bring back a dropped problem.

The page has one row for each problem. When the coding agent and a reviewer report the same one, the row shows the text of the first
and names both.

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
other work orders do not show the problem. This applies to findings of the agent, the reviewers and the gate, as it is read from the
table and not copied to the findings.

A problem with no decision is on the page only while its finding is open. Example: the gate does not give a semgrep result again, so
the finding is `fixed`, and the page asks for no press.
The page also leaves out an undecided problem when an Important finding of the run on the same line is open, disputed or fixed;
a reviewer that names another line does not hide it.

**The pull request** does not contain these problems any more: not in its text, its counts, the verdict comment or the prompt of the
review brief. They are not a part of the change, and a public pull request is a bad place for them. Today the open ones are there.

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

- A row shows the effect, which the page does not get today (`why` of the finding).
- The number in the title counts the problems that have no decision.
- "Dropped" is closed at first. A dropped problem there still has "Make ticket", for a wrong press.
- The buttons work in each state of the run, also after the merge.
- Without an issues link, "Make ticket" is off and the reason is below the list, for example "no issues link for billing".
- The problems do not count in the open findings, the verdict, the merge button or the start of the next work order.

### 5. "Make ticket"

1. The target is the issues link of the repo of the run, else that of the system of the TDD. The part of `ticket_target` that goes
   from a repo and a system to a target becomes a function of its own, and both use it. An integration run also uses its repo first,
   as the problem is in a repo.
2. The row is written as `pending` before the call. Then Meridian looks for a ticket with the key, and makes one only when there is
   none. So a lost reply does not give two tickets.
3. An error of the tracker gives `failed` with its one-line text. The page shows it, and the button stays on.

One press at a time: a second press on the same problem waits, and then gets the ticket of the first.

The title is the file name and the first line of the problem, cut at 120 characters. The body has the problem, the effect, the file and the line
with its text, the commit, the title of the work order with its link in Meridian, and the key line. A problem of the dependency audit has
no file: its title is its first line.

Agent text can hold `@name`, which notifies a person on GitHub, or HTML, which hides text. The present `clean` does not stop this,
also not in pull requests. One new function makes such text harmless, and the ticket and the text of the pull request both use it.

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
- The problems start no fix round and do not change the verdict. After "Start again" they are not in the brief of the agent.
- The pull request, its counts and the verdict comment do not contain them; `@name` and HTML from an agent have no effect there or in
  a ticket.
- Web: the list, the states of the buttons, the failed press; a look at the rendered page.
- One live run of the coding agent in a small repo with one planted defect beside the task and some ugly but correct code. Good: the
  defect is reported or the list is empty, and the ugly code is not reported.

## Known limits

- A different defect on the same line as a decided problem is not shown. This is also so for a line with the same text at another place
  in the same file, for example a second `except Exception:`.
- A problem whose ticket was closed does not come back when its line has the same text again.
- A new run of a work order replaces the old one on the page, so undecided problems of the old run are not visible there.

## Left to the builder

Names inside the components, the layout details of the list (through impeccable), and the wording of the prompt within part 1.
