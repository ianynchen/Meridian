# Findings proven by a run (MERIDIAN-170)

Parent: MERIDIAN-149. Specs: `2026-12-09-development-stage-design.md`, `2026-12-13-pr-review-design.md`,
`2026-12-15-red-proof-design.md`. Research: `docs/research/coding-and-review.md` §2.9 (pstack
`interrogate`: "A finding survives only when a run proves it").

It builds on MERIDIAN-169 (PR #163): it uses the part that puts the clone back on its head.

## Why

A review finding has a `path:line` and a quote that code checks. But nothing runs: the reviewer can only
read. So the reviewer can be wrong about what the code does, and the coding agent must first find out if
the finding is true. Example: "a refund over the cap is accepted". With a run, the finding carries
`refund(10000, 6000)`, the output `result 10000`, and the expected result, at most 5000.

## Goals

1. Each reviewer session before and after the PR can compile code and run tests and scripts.
2. A finding can carry a proof: a command that Meridian itself ran at the head, and the output line that
   shows the wrong result. Code checks it.
3. The coding agent gets the proof, so that it starts with a failing run and not with a search.
4. The owner sees which findings are proven, and what the run showed.

## Non-goals

- A finding with no run stays as it is, also an Important one (owner, 2026-12-15). Example: a missing
  permission check can be hard to show with a run. "Proven" is more evidence, not a condition.
- A second run by Meridian of the same command at the same head. Meridian made the first run itself.
- A change of the merge verdict. A proven and an unproven Important finding count the same.
- Proof of a finding of code (gate, CI, weakened check). It has its own output.

## Anti-goals

- A repro file of the reviewer in a commit, or in the clone when the coding agent works.
- A finding marked as proven by a command that nobody ran.
- A review that takes hours because each lens runs the full test suite.

## Approaches (owner, 2026-12-15)

- **A. One tool `run`; Meridian runs the command (chosen).** The reviewer keeps its read tools and gets
  one more. The command runs in the clone, where the packages are installed, in the sandbox of the gate.
- **B. A full shell session in an own copy, then a second run by Meridian.** The reviewer has the most
  freedom. But each lens needs a copy with installed packages, and each proof runs two times. Not taken.
- **C. The reviewer writes a command and never sees its output.** A typing error loses the proof, and the
  owner ruled that the review run gets the tools to compile and run tests. Not taken.

A throwaway test with a real session showed two things. A tool call of 4 minutes works. And the reviewer
proved a bug with a script that ended with exit code 0. So the exit code cannot be the proof, and this
design uses an output line.

## The tool `run`

Input:

- `command`: a shell command, from the root of the clone;
- `files`: a list of new files (`path`, `text`), which can be empty.

What it does, in this order:

1. It waits until no other run uses this clone. The lenses of the PR review share one clone.
2. The clone is at the head of the review: no changed file and no file that git does not know, except
   ignored files (the installed packages).
3. It writes the files. A path outside the clone, a path through a link, and a path that exists are
   refused with a text that the reviewer can act on, and the run takes no number. The same for a file that cannot be
   written, and for a NUL in a file. So the reviewer can add a test file, and it cannot
   change a file of the repo.
4. It runs the command in the sandbox, with the rights, the network list and the environment of the gate's
   check commands. One difference: the command cannot write in `.git`, so it cannot commit or move the head.
5. It puts the clone back on the head and removes the files that it wrote, also when git ignores them. It
   does this also after an error, a time limit or a stop.

Output: `run <n>: exit <code>`, then the last 200 lines of the output. The text is cleaned as the gate
cleans it. `<n>` counts the runs of the session from 1. A command that reaches its time limit gives
`run <n>: stopped after <time>`. The output counts in the read budget of the session, as a file does.

**A hard stop of the computer** can leave the files in the clone. The tool uses the marker file of
MERIDIAN-169: at its start, `meridian serve` puts such a clone back on its head. A left file that git
ignores stays in that one case (recorded).

**The time.** One command has at most 10 minutes. All commands of one session end at the latest 25 minutes after
the session starts, and the wait for another lens counts. So a command gets the shorter of 10 minutes and the time
that is left. With no time left, the tool answers "the run time is used; write your answer now", and the reviewer
gives its other findings with `proof: null`. Example: a lens starts its second command after 20 minutes; that command
gets 5 minutes. The two values are constants in the code. They are not in `meridian.toml`: today no limit of the
development reviewer is. The 25 minutes also keep each tool call below the 30 minutes after which Tradewind ends a
silent turn.

**The end of a session.** When a session ends, also by an error or a cancel, Meridian stops its running command and
waits until the clone is back on its head. Only then does the review go on, so a fix round never starts in a clone with
a repro file. This matters when one lens fails and the others are cancelled.

**Who gets it:** the review before the PR, the re-review, each lens, the verifier, and the answer to a
dispute. The session that writes the review brief does not get it: it judges nothing.

## The proof of a finding

Each finding of the review, the re-review and the lenses gets a field `proof`: `null`, or

- `run`: the number of the run in this session;
- `line`: one line of that output, exactly, that shows the wrong result;
- `expected`: the result that the brief or the contract asks for.

Code checks it as it checks the quote: the run exists in this session, the line is not blank, and it is a
line of that output (spaces at the start and the end do not count). The line `run <n>: …` counts as output:
it can show a crash or a hang.

- **The check passes:** the finding is proven. It keeps the command, the files, the line, the expected
  result, the exit code, and at most 40 lines of the output around the line.
- **The check fails:** the finding stays, with its quote check only. It keeps one line with the reason,
  for example "run 3 does not have this line". Its severity does not change.

Meridian does not judge if the line really shows the defect. The verifier, the coding agent and the owner can
see the command and judge it.

The findings that code makes from an unmet spec entry have no proof.

## Where the proof goes

- **The verifier** gets the proof of each finding. It may drop a proven finding only for one of two reasons:
  the expected result is not what the brief or the contract asks for (`wrong_expected`), or the command does not use
  the code as a real caller does (`not_real_use`). It gives that reason in a new field of its answer, `proof_wrong`, else
  `null`. Code keeps a proven finding that the verifier drops with `null`, with the verifier's text. A wrong proof
  alone is no reason to drop (code review, 2026-12-16): the verifier then judges the finding as one with no proof. It can use `run` to decide a finding that it would drop today
  because it "cannot decide".
- **Duplicates.** The verifier groups the findings of one defect, and code keeps the first of the group with its text and
  its severity. When the first is not proven and another one is, the kept finding gets the proof of the first proven
  one. The same holds when Meridian joins two reviewer findings at one place before the PR. So a proof never changes a
  severity.
- **The coding agent** gets the proof with the finding, in each fix round. The prompt says: write the files, run
  the command and see the wrong line first; then fix; then see the expected result. Add the case to the repo's
  tests when no test covers it. The files of the proof do not go into the commit as they are.
- **The re-review** gets the proof of each open finding. The reviewer runs it again at the new head before it
  says `addressed` or `not_addressed`.
- **A dispute answer.** The reviewer may run a command to check the evidence. Today the prompt says that output
  with no code is only a claim, because the reviewer cannot run anything.
- **The owner** sees on the work order page the tag "proven by a run" on the finding, and, when opened, the
  command, the files, the output with the line, and the expected result. A refused proof shows its reason there
  in one line. In the PR text, an open finding gets one more line: "Proven by a run: `<command>` gave `<line>`,
  expected <expected>". The finding in the API gets a field `proof`.

## What the prompts say

The system prompts of the review, the lenses and the verifier, and the prompts of the re-review and the dispute
answers, say today "You cannot run code". They change to:

- when to run: to decide or prove one finding, with the smallest command. Example: one test file, or a script of
  five lines. Not the full check command and not a linter: the gate runs them;
- how to prove: the command must use the changed code as a caller does, and print or assert the result, so that
  one line shows it. Example: `print("refund", refund(10000, 6000))`;
- a finding that no run can show is still a finding, with `proof: null` and no lower severity;
- an error of the command itself (a wrong import path, a missing package) proves nothing;
- `proof` scenarios of the work order: the run report is the first evidence. When it has no run of the test, or
  the reviewer doubts it, the reviewer runs that test;
- the dispute of a red proof finding: the reviewer can now run the command at the head, to see if it selects the
  test. It cannot run it on the old code.

## Constraints

- No migration: the proof is in the `detail` of the finding (JSON).
- The command and the files are stored exactly, with their lines and spaces: the coding agent must run them again. The
  usual cleaner makes one line of a text, so a Python file would not run. They hold no local path: the reviewer works
  from the root of the clone, and it sees `.` in the output in place of the run folder. The PR text cleans the command
  and the line, as each text there.
- The command runs only under `srt`, as the commands of the coding agent do. The reviewer reads text of the PR that
  others can write, and it now can run commands: the sandbox gives it the same rights as the coding agent, which
  reads the same findings. No new risk class.
- No session of the coding agent runs in the clone while a reviewer works. The states of the run give that today.
- It works for each language: the reviewer picks the command.

## Known limits (recorded, not built)

- The PR review takes longer: the lenses share the clone. Their commands add at most 25 minutes, and those of the
  verifier at most 25 more. In a repo with slow tests, some lenses get no time to prove a finding.
- A line can be true and prove nothing (a wrong `expected`). The verifier checks this after the PR; before the PR the
  coding agent can dispute it.
- A command can change an ignored file (a build folder, an installed package). The next run and the gate see that. The
  check commands of the gate have the same effect today.
- A test that needs a service which the sandbox does not reach (a database) cannot run. The finding stays with
  `proof: null`.

## Left to the builder

The names of the parts, where the tool lives, and how a run records itself in the session. The look of the tag
and the opened proof follows the work order page as it is.

## Tests (through the real path, test first)

- The tool on a real git clone with real commands: exit code and output; a new test file is there for the run and
  gone after it; an ignored file that it wrote is gone too; the clone is at its head after a good run, an error, a
  time limit and a cancel; the marker of a hard stop is repaired at the start of serve.
- Refused: a path outside the clone, through a link, and of an existing file. A commit by the command fails, and the
  head does not move.
- Two sessions that run at the same time do not see each other's files.
- The time: a command past its limit; a wait past the 25 minutes; a call after them.
- A lens that fails while another one runs a command: the clone is at its head before the run leaves `pr_review`.
- The proof check: a right line; a line that is not in the output; a run number that does not exist; a blank line.
  A failed check keeps the finding and its severity.
- An Important finding with `proof: null` goes into a fix round as today.
- The proof is in the fix prompt, the re-review prompt and the verifier prompt, and a Python file in it runs after the
  store and the prompt. A duplicate group keeps its first finding, with the proof of another one.
- A proven finding that the verifier drops: kept with `null`, dropped with each of the two reasons.
- The API and the page: a proven finding, a refused proof, and an old finding with no proof.
- Live, with the subscription and not in CI: one work order with a planted bug, from the review with a proof to the
  fix and the re-review; and one PR review.
