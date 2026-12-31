# A guard for the tests of earlier scenarios (MERIDIAN-294)

Status: approved by the owner, 2026-12-30.

## Intent

A low-level TDD has the scenario IS-PAY-03: "A refund above $500 is refused." Work order 4 builds it with the test
`test_refund_cap`, and it is merged. Later, work order 12 changes `test_refund_cap` from $500 to $1000. All tests are green, and
the TDD still says $500. The next agent that reads the TDD builds from a wrong rule.

Meridian must see this, and the owner must decide which one is right. A study of 257 repos
([arXiv 2612.40537](https://arxiv.org/html/2612.40537)) recommends the same: keep the link from scenario to test, and ask when a
linked test changes.

**Goals**

- A run that changes the test of an earlier scenario cannot reach the merge with a silent contradiction of the approved text.
- An edit that keeps the rule (a new test in the same file, a renamed function, a moved test) asks the owner nothing.
- The agent that changed the test does not judge its own change.

**Not goals**

- Tests that people wrote, or that no Meridian run reported as the test of a scenario.
- A change in a shared test helper with the test file itself unchanged.
- Commits that the owner pushes to the branch.
- A comparison of all code with all documents (MERIDIAN-159 has a part of that).

**What would make it a failure:** questions about harmless edits. The owner would then stop reading them.

## Decisions of the owner (2026-12-30)

1. A changed scenario stops the way to the merge until the owner answers.
2. Approach A below, and the coding agent gives its reason.

## Approaches

| | How | Trade-off |
|---|---|---|
| **A (chosen)** | The old test runs on the new code. Only when it fails, an independent agent compares the new test with the scenario | Few false alarms, code decides most cases; some more test commands |
| B | The independent agent judges each edit | Simpler; an agent also for harmless edits |
| C | The coding agent says "changed" or "unchanged" | Cheapest; it judges its own work |

From other products: the reason of the coder and the separate judge come from Fagan; "a person decides if the document or the code
is right" comes from 8090. No product that we read runs the old test first; that is normal regression testing.

## How it works

### 1. The links

The report of each run already has, for each `proof` scenario, the `path`, `name` and `command` of its test. No new table is
necessary: Meridian reads the merged runs of the same repo, of all projects.

- A link is: the scenario's id, the document that holds it, and the place of its test (`path`, `name`, `command`).
- The newest merged run that names a scenario of a document gives its place. A run gives a new place for an earlier scenario when
  its check found one (part 4: the test that the judge named), so a moved test keeps its link.
- The text of the scenario is the one of the latest ratified revision, not the one that the earlier run read. When the scenario is
  not in that revision any more, there is no link.
- The scenarios that the present run has in its own `proof` are left out: the red proof and the reviews check those.
- Before the pull request, only runs that were merged before the present run started count.
- After it, a run that was merged later counts too, but only when the start of the present run's own change has the name of the test.
  This is so after a merge of the base branch. Before that merge, the present run never had the test, so it did not remove it.

### 2. The reason of the coding agent

The report and the answer of a fix round get one more list, `changed_tests`: `path`, `name`, `why`. The agent gives an entry for
each test that was there before and that it changed, moved or removed.

Code checks it: when the change touches a file that a link names, and the list has no entry with that path, the report goes back to
the agent with one line that names the file and its scenarios. When the agent only added tests to that file, it says so in `why`.

The system prompt of the coder gets one rule: do not change an earlier test to make it green; change it only when the work order
needs another behaviour, and say why.

### 3. The old test on the new code

For each link whose test file is changed or deleted in the run's own change:

1. Meridian puts the test files of these links back to their old text. All other files stay at the head.
2. It runs the command of each link in the sandbox. Each command has a limit of 10 minutes.
3. The result is `held`, and nothing more happens, only when the command exits 0 **and** the test is still there: its file is at the
   head, and its name is in that file.
4. In each other case the scenario goes to the judge: a red command, a deleted, moved or renamed test, or a link with no command.

A link is also checked when its test file is as before, but the owner answered a question about the same text, or its last result was
not `held` and not `proves`. When its old test is red then, the result is `fails` and there is no judge: the test is back, but the
product does not pass it. The coder gets an Important finding with the output, and it can dispute it only when the owner did not
answer. The finding closes when the old test passes. Code never reads an answer of the owner: until the judge has read this same
answer as `keep`, a red old test goes to the judge too, and with `new_rule` the run stops as in part 5.

Some languages keep tests in the product file (Rust: `src/*.rs`). The old file would then bring the old product code back, and the
result would mean nothing. When the file is not a test file by Meridian's rule for that language, the scenario goes directly to the
judge.

### 4. The judge

One agent session for all scenarios that are left, one tier above the coder, with the read tools and the test runs of the clone. It
is set up as the check against the decisions is. For each scenario it reads the text in force, the old and the new text of the test
file, the output of part 3, and the reason of the coder, which is marked as a claim. It gives one result:

| Result | Meaning | What follows |
|---|---|---|
| `proves` | A test at the head still proves the text in force. The answer gives its `path`, `name` and `command` | Nothing. The place is the new link |
| `other_rule` | A test at the head expects something that the text does not permit. The answer quotes the text and the test | A question to the owner (part 5) |
| `no_test` | No test at the head proves the scenario | An Important finding for the coder: "The change removed the test of IS-PAY-03" |

For each `proves`, code then runs the `command` at the head, as in part 3, also when the answer is used again: a red one is `fails`,
because the test has the rule but the product does not pass it. A command that runs no test and exits 0 passes. The coder can
dispute this finding, also when the owner kept the scenario: the command of the judge can be wrong.

Code checks the answer: one result for each scenario, a `path` that is a file at the head, and quotes that are in their texts. What
is wrong is asked for one more time. If it is still wrong, the check gave no answer, and the run (or the round after the pull
request) fails with that reason. This is stricter than the check against the decisions, which goes on: a guard that goes on without
an answer is silent.

When the TDD already has the new rule, the judge compares with the new text and the result is `proves`: no question.

A `no_test` finding goes through the normal rounds. When the coder disputes it, the owner sees the dispute.

### 5. The question

The question goes to the document that holds the scenario, on that scenario, as a blocking question. It can be a document of another
project of the same repo. Example:

> Which one is right, the scenario or the new test? IS-PAY-03 says: "A refund above $500 is refused." The test `test_refund_cap` now
> expects that a refund of $900 is accepted. The coding agent says: "Premium customers get a higher limit." The work order: WO-12
> (Premium refunds)

**Before the pull request** the run stops, as it does for a design gap. No pull request is opened. The owner answers and closes the
question, and presses "Start again". As after each design gap, the coding agent starts first, with the answer in its brief. Then the
check runs again:

- **The owner corrected the document:** the judge finds `proves`, and the run goes on.
- **The owner kept the scenario:** the coder gets an Important finding with the owner's answer, and it cannot dispute it. It restores
  the rule, the old test passes, and the finding closes. The owner is not asked a second time for the same scenario and text.
- **The owner said that the new rule is right, but the document still has the old text:** the run stops again and says which document
  to correct. It never tells the coder to undo the new rule.

The owner's answer is free text, so the judge reads it and says `keep` or `new_rule`. Code does the rest. "Start again" is refused,
with the name of the document, while the document that holds the scenario has a correction that is not ratified: else the check would
read the old text.

When scenarios of more than one document are in question, the run asks for one document at a time.

**After the pull request** a fix round can change an earlier test. The finding stays on the page of the pull request, it waits for
the owner, and no round takes it. The verdict is "has issues". The finding and the question are written only after the push of that
round, so there is no question about code that is not in the pull request. The owner can:

- write a note that tells the agent to restore the rule; or
- press "Merge", which asks again because a finding is open, and accepts the new rule. The question on the document stays open until the document is corrected.

An open question on a ratified document stops only the next ratification of that document. It does not stop other runs, also not those
of another project.

### 6. When the check runs

Before the first review, after each fix round, and in a round after the pull request that made a new head. An integration run has its
scenario step at these places today; a component run gets them. The owner then gets the question before the reviews use time.

An answer of the judge is used again while the text of the scenario and the test files are the same. A new session starts only for
what changed.

The check applies to component runs and to integration runs. A system scenario is a link too. Its question goes where a dispute about
a system test goes today: to its flow on the TDD. Its text is in the integration plan, so that is the document to correct.

In an integration run the test agent takes a `no_test` finding. A finding "the owner kept the scenario" goes to the correction agent
first when the run changed product code, else to the test agent. A `fails` finding goes to the correction agent. The hand-over
between the two agents exists already.

### 7. What the owner sees

- The history of the work order: "Earlier tests: 3 checked, 2 held, 1 other rule".
- The finding, with the scenario, the quote of the test and the reason of the coder.
- The question in the places where a design gap is shown today.

No new page and no new button. Each check writes a log line and a count by result (`held`, `fails`, `proves`, `other_rule`,
`no_test`, `no_answer`) to the metrics, and the judge session has its trace as each other agent session.

There is no switch to turn it off.

## Components

Each has one responsibility:

| Part | Responsibility |
|---|---|
| Links | From the merged runs and the ratified documents to a list of links. Starts no agent and no command |
| Old test step | From links and a head to `held` or the output. Knows no agent and no store |
| Judge | One session, typed results. Writes nothing |
| Findings | From the results to findings, the event and the question |
| Guard | Puts the four in order. The loop before the pull request and the loop after it both call it |

## Errors

- The old test reaches its time limit: it goes to the judge, with that text as its output.
- The time limit of the whole step, or a missing sandbox tool: the run fails with the reason, as in the gate.
- A document that cannot be read or was deleted: no link.

## Tests

Tests first, each through the real path with a real git repo and a real database:

1. The $500 to $1000 example stops the run, with one question on IS-PAY-03 and no pull request.
2. A new test in the same file: `held`, and no agent session starts.
3. A renamed product function: the old test fails, the judge gives `proves`, no question.
4. The TDD already has the new rule: no question.
5. A moved test: the next work order that changes it at its new place is checked.
6. A deleted test, with no change of the product: a finding for the coder, no question.
7. After the owner keeps the scenario: a finding with the answer, no second question. After "the new rule is right" with the old text:
   the run stops and names the document, and the coder gets no finding.
8. The same in a round after the pull request: verdict "has issues", no automatic round for it. After a refused push: no question.
9. One live run with a real agent on the example, outside CI.

## Left to the builder

Names of files and columns, the prompt texts, and the split into tasks.

## Known cases, recorded and not built

- A test command that finds no test and exits 0 (for example after a rename that no run reported) gives `held`.
- Two runs of the same wave that change the same test file: the second one checks the tests of the first only after a base merge.
- After the pull request, a corrected document does not close the finding by itself: "Merge" is the end. The check runs again
  only on a new head.
- The document of the question is in work by another agent at that moment: the question is refused, and the run fails with the reason.
  "Start again" repeats it.
