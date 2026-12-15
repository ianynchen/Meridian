# Red proof at the gate (MERIDIAN-169)

Parent: MERIDIAN-149. Spec: `2026-12-09-development-stage-design.md`. Research:
`docs/research/coding-and-review.md` §5 (100x, pstack, superpowers TDD "Watch it fail.").

It builds on MERIDIAN-178 (PR #161). Approved by the owner on 2026-12-15.

## Why

The prompt tells the coding agent to see each new test fail before it writes the code. Nothing
checks that. Example: the agent adds `test_refund_cap`, and the test also passes on the code before
the change. It proves nothing about the new cap, CI is green, and nobody sees it.

## Goals

1. For each proof scenario of a work order, Meridian itself sees the test fail on the old code and
   pass on the new code.
2. A test that passes on the old code is a finding that the agent must fix or dispute.
3. It works for each language, with no code for each test tool.
4. A refactor does not need the owner each time.
5. The owner sees the result on the work order page and in the PR.

## Non-goals

- Tests that are not the test of a proof scenario. The agent may add them; Meridian does not run
  them on the old code.
- A judgement of why a test is red. A test that cannot import its module on the old code is red.
- A mutation check (later, see the research).

## Anti-goals

- A gate that leaves the clone on the old code.
- A refactor work order that always ends at the owner.
- A finding that the agent cannot close or dispute.

## Approaches (owner, 2026-12-15)

- **A. The agent gives the command (chosen).** It already names the test file of each scenario. It
  adds the command that runs only that test, and Meridian runs the command on both versions.
- **B. Meridian finds and runs the new tests.** It covers each new test, but each test tool needs
  its own code, and a repo with an unknown tool gets no check. Not taken.
- The full check command on the old code: one red test hides ten useless tests. Not taken.

## The command in the agent's answer

- Each entry of `tests` in the answer of a coding session gets a required `command`: "The shell
  command that runs only this test, from the root of the clone". Example:
  `uv run pytest tests/test_refund.py::test_refund_cap`.
- A blank `command` of a proof scenario is a problem of the report, as a missing entry is today: the
  agent gets the repair prompt.
- **After a fix round.** A fix can rename or move a test, so the answer of a fix round gets a required
  list `proof` with the same four fields. It holds only the entries that changed, so it is mostly
  empty. For a scenario that changed, it gives all the tests of that scenario: they replace the
  scenario's entries in `run.report`. The checks of an entry
  are those of the coding answer (its file is in the last commit, its command is not blank, its
  scenario is one of the work order). This also repairs an old gap: today a moved test file gives the
  verdict reason "The test file … is not at the head", and nothing can correct it.
- **A fix of the command only.** A wrong command needs no commit. So a finding of this step may be `fixed`
  with an empty `commit` when `proof` has an entry for its scenario.
- **When it is stored.** The gate of the round uses the new entries at once. Before the PR they are
  stored at once too. After the PR they are stored only when the round's commits are in the PR: a
  rejected push must not leave a report that names a test that the PR does not have.
- The prompts `code.md`, `code-system.md`, `code-fix.md` and `code-fresh.md` say what the command is,
  and that Meridian runs it on the code before the change, where it must fail.

## The step in the gate

Input: the clone at the head, the base commit, and the test entries of the proof scenarios.
Output: findings and one note. It runs in each gate, after the check commands and before the scans,
in the same sandbox, environment and time limit as the check commands.

1. **On the new code.** Run each command once. A command that fails gives a finding (below), and it
   does not run on the old code.
2. **Put the old code back, in the clone.** Each file that the run changed goes back to the base
   commit, and each file that the run added goes away. The test files stay as they are at the head.
3. **On the old code.** Run each command that passed in step 1. Exit code 0 is a finding. Another
   exit code is the proof. A test can wait without end for something that only the new code does. So
   each command here has its own limit: 3 times its time on the new code, plus 5 minutes. A command
   that reaches it is red, which is the proof.
4. **Put the clone back on its head,** also after an error, a timeout or a stop: tracked files as in
   the head commit, untracked files that git does not ignore removed, as `reset` does for a PR round.

Two entries with the same command run it once.

**Why in the clone.** The clone has the installed dependencies (`node_modules`, `.venv`). A new checkout
has none, so each command would fail there for the wrong reason, and the proof would be false.

**A test file** is a path that an entry names, or a path that the weakened-check scan takes as a test
(`_is_test`). That rule does not know Java, Kotlin, Go and Ruby tests now. It gets a folder `test` or
`spec` in the path, and the names `*Test.java`, `*Test.kt`, `*_test.go` and `*_spec.rb`. So a deleted
test in these languages also becomes a weakened-check finding, which is right. A file in a
`__snapshots__` folder also stays at the head: an old snapshot would make a new UI test pass on the old
code.

**A hard stop of the computer** between steps 2 and 4 would leave the old code in the clone, and "Start
again" would open the coding session on it. So step 2 first writes a marker file in the run folder,
and step 4 removes it. When `meridian serve` starts, it does step 4 for each run folder that has the
marker, before the first poll and the first run.

**The base** is the base that the gate already uses: the run's base commit before the PR, and the start
of the run's own change after a base merge.

## The findings

Two sources, severity Important, with the path of the test file:

| Source | Case | Text |
|---|---|---|
| `gate:red-proof` | green on the old code | "The command of the test <name> exits 0 on the code before the change, so it does not prove the scenario <scenario>. Command: `<command>`. Change the test or the command so that it fails without the change. If the work order adds no new behaviour (a refactor), dispute this and say so.", then the last lines of the output of that run |
| `gate:proof-command` | red on the new code | "The command of the test <name> fails on the change: `<command>`", then the exit code and the last lines of the output |

The gate knows a finding again by its source, its test file, its scenario and its test name, not by its
text: the command and the exit code can change.

**A fix** works as for the other gate findings: the next gate runs the step again, and a finding that it
no longer gives is `fixed`. For `gate:red-proof` this includes a finding whose dispute was rejected.

**A dispute of `gate:proof-command`** waits for the owner, as for each gate finding today.

**A dispute of `gate:red-proof` goes to the reviewer, not to the owner** (owner, 2026-12-15). This is an exception to the
parent spec ("No reviewer answers a code-raised finding"). The finding itself is true: the command does
exit 0 on the old code. The question is if that needs a fix, and the reviewer can judge that. It gets
its own prompt, with the brief, the diff of the run, the finding with its output, and the dispute. The
rule of the prompt: accept only in these two cases, else reject.

- **No new behaviour.** The scenario holds on the code before the change by intent (a refactor, or
  behaviour that the work order keeps).
- **No test of the old code** (added after the final review). The output or the diff shows that the
  command did not test the code before the change: no test ran, or the file of the test also holds the
  new code. The test itself checks the scenario. And no small correction gives the proof: no option of
  the test tool makes the command fail when no test runs, and the repo keeps its tests in the code files.

The agent disputes only these two. In each other case it corrects the test or the command. Example:
`pnpm --filter billing test` exits 0 when the old code has no package `billing`; with
`--fail-if-no-match` it fails.

- Accepted: the finding is closed (`dispute_accepted`).
- Rejected: the finding is `dispute_rejected` and waits for the owner at the merge, as a rejected
  dispute of a reviewer finding does. The owner can overrule it.
- A later gate raises neither of them again. Without that rule, a rejected dispute gives a new finding
  and a new dispute without end, because a round with only disputes does not count for the cap.

Example: a work order moves the refund code to its own module. `test_refund_total` passes before and
after the move. The agent disputes: "No new behaviour: the test holds the present total." The
reviewer accepts, and the PR passes.

## What the owner sees

One note in the gate section of the page and in the PR text: "Red proof: 3 of 3 tests failed on the
code before the change." A run whose report has no commands (coded before this change) gets
"Red proof: not done (the report has no test commands)" and no finding.

## After the PR

A repo with CI runs no gate after the PR, so the proof is from the last gate before it. In a repo with
no CI, the gate of a fix round includes this step.

## Constraints

- No migration: the command is in the report (JSON), and the source of a finding is text.
- The command is text of the agent and runs only under `srt`, with the rights that the agent had.
- The output is cleaned as the output of a check command is.

## Known limits (recorded, not built)

- A scenario for a new module is red on the old code because the import fails. That is a weak proof.
  The reviewer still reads the test.
- A test in the same file as the code (Rust `mod tests`): the code stays with the test, so the test
  passes on the "old" code. In a new module, the old code does not name the file, so `cargo test` runs 0
  tests and exits 0. The agent disputes it with the output, and the reviewer accepts when the test
  checks the scenario. Such a scenario has no red proof.
- The time: each test runs two times in each gate. It counts in the gate's time limit.
- Old build output (Maven, Gradle, TypeScript) can make an old-code run use a new class. These tools
  compile again when a source file changes; the live test of a first Java repo must check it.

## Tests (through the real path, test first)

- The gate on a real git clone with real commands: a test that proves the change; a test that passes on
  the old code; a command that fails at the head; an added, a changed and a deleted code file; a
  helper file in the test folder.
- A command that hangs on the old code is red at its own limit, and the run goes on.
- The clone is at its head after each end of the step: good, error, timeout, cancel, and the marker of
  a hard stop at the start of serve.
- The loop: the finding goes into a fix round; a renamed test in `proof` closes it; the next gate raises
  neither an accepted nor a rejected dispute again; a test that is right later closes a rejected one.
- The reviewer's prompt for the dispute has the brief, the diff and the dispute.
- A rejected push after the PR leaves the entries of `run.report` as they were.
- The report checks: no command, a `proof` entry with an unknown scenario or a missing file.
- The PR gate of a repo with no CI gives the same result.
- An old report with no commands gives the note and no finding.
- Live, with the subscription and not in CI: one small work order end to end, and one refactor.
