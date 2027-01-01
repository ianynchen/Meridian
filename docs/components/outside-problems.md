# Problems outside the task (MERIDIAN-296, MERIDIAN-181)

Status: built, 2026-12-31. The design and its reasons are in
`docs/superpowers/specs/2026-12-31-problems-outside-task-design.md`. How to use it is in `docs/RUNBOOK.md`, "Problems outside
the task".

An agent that builds one thing can see a defect in code that its task does not change. Example: it adds a discount to an
order, and the function next to it rounds each line before the sum. The agent does not correct it. The owner sees it on the
work order page and presses "Make ticket" or "Drop".

An outside problem is a finding with the severity `pre_existing`, from the coding agent, a reviewer or the gate.

## Parts

Below `application/`:

| Part | Its one task |
|---|---|
| `development/outsidereport.py` | Takes `outside_problems` out of a report, and says by code which entries the run keeps (pure) |
| `development/outsideproblems.py` | The key, the two presses, the text of the ticket, and which problems a page shows |
| `development/outside_metrics.py` | The metric `meridian.outside_problems` and its log line |
| `development/findings.py` | `is_outside`: the one test for "outside problem" |
| `development/report.py` | The report field of the first session, and `harmless` for agent text that goes to a tracker |
| `tickets/service.py` | The target of the ticket, and one ticket for each key |
| Table `outside_problem` (migration 0062) | One row for each problem that got a press |
| Prompts `code-system.md`, `integration-test-system.md` | What to report |
| Web `Problems.tsx` | The list and the buttons |

## The report

The first session of a run gives `outside_problems`: `path`, `line`, `quote`, `problem`, `effect`. A fix round has no such
field. The entries leave the report before it is stored, so there is one copy.

A wrong line number is corrected when the quote is the text of exactly one line of the file at the head: `check_quotes` does
this also for the reviewers and the decision check. Else code removes an entry whose line or quote is wrong. It also removes
an entry when the file is not there, when the change added the line, when the run has the
problem already or the owner decided it, when the report has it two times, or when the run has three problems of its agents.
A removed entry is a `dropped` finding with the reason. An entry that does not hold the schema (a missing field, a line
that is not a number, an empty problem) is not stored at all. No entry causes a repair turn or fails the run.

When the change calls or exposes the broken code, the defect is part of the task, and the prompt tells the agent not to
report it here. The reviewer before the pull request gets the kept reports as claims of the agent (`code-review.md`). It does
not raise one again as `pre_existing`. When the change causes or exposes the defect, it raises it with its real severity, and
the fix rounds take it.

## The same problem

The key is the repo, the file and the text of the line without the spaces at its ends. A problem of the dependency audit has
no line: its key is the repo, the package and the id of the advisory. A problem with a ticket or dropped is decided: only the
work order of the press shows it.

## What the page leaves out

The page does not show an undecided problem when the run has an Important finding with the same key in the state `open`,
`disputed`, `dispute_rejected` or `fixed`: the run handles the defect itself. An `overruled` or `dropped` one does not hide it. A
problem with a press of this run stays.

## Known limits

- A reviewer that raises the defect on another line does not hide the problem.
- The run corrects an Important finding on a line, and an old line of the same file has the same text: the page does not show a
  problem of the old line.
- A different defect on the same line as a decided problem is not shown. This is also so for a line with the same text at
  another place in the same file, for example a second `except Exception:`.
- A problem whose ticket was closed does not come back when its line has the same text again.
- A new run of a work order replaces the old one on the page, so undecided problems of the old run are not visible there.
- With GitHub, `find` reads only the newest 100 issues of the token's user. A second press after a lost
  reply, with more than 100 newer issues, makes a second ticket.
- "Drop" after a lost reply forgets a ticket that can exist in the tracker.
- `harmless` puts an invisible character after each `@` and `<` of agent text, also in code words, for example
  `@pytest.fixture`. A copy from GitHub has that character.
