# Agents build the integration work orders: design (MERIDIAN-158)

Status: approved by the owner, 2026-12-29.

## Why

Each component is coded, tested and reviewed alone. Nobody runs the components together, so a defect between two of them reaches the
owner. Example: Orders sends a price in dollars, and Billing reads it as cents. Both have green tests.

The integration plan already names the tests that find this: the system scenarios (`SYS-…`) and the integration work orders (`IWO-…`)
that build them. Meridian does not start these work orders. The Projects page says "Build IWO-… by hand".

Research (docs/research/software-factories.md) gives two rules. A test that the author of the code writes agrees with the code, also
when the code is wrong. And a wrong acceptance test makes agents damage good code. So another agent writes the test, and a dispute about
the test goes to the owner.

## Goals

- "Start wave N" also starts the integration work orders of a system with one repo.
- The test comes from an agent that did not write the code. It uses the real modules, and a real database or service when the scenario
  needs one.
- When the test finds a defect, a second agent corrects the code in the same pull request. It cannot change the test.
- Meridian proves that each test can fail, before the owner sees the pull request.

## Not in this work

- A system with more than one repo. Its integration work orders stay as they are: built by hand.
- A system integration environment and a performance environment. "Write the test" and "where the test runs" are two separate parts in
  the code, so that a later environment replaces only the second part. This work builds no interface, setting or option for them.
- Starting the real application after each wave (MERIDIAN-293). A guard for the links between scenarios and tests (MERIDIAN-294).
- Docker in runs on Linux, and a container for each run (MERIDIAN-142).
- A change to the integration plan's document type. An integration work order still has no tier.

## What would make this a failure

- A green test that uses a stand-in for one of the modules of its scenario.
- An agent that makes the test green by a change of the test.
- An agent that changes correct code to satisfy a wrong test, and nobody asks the owner.
- Containers, volumes or networks that stay on the machine after a run.

## Decided by the owner, 2026-12-29

1. A real, full integration test. Start small: only systems with one repo. The other environments come later.
2. A second agent corrects the code, in the same pull request. It cannot change the test, and code checks this. When it says that the
   test is wrong, the owner decides.
3. One switch on the Settings page, "Docker and local services in runs", for all runs, also the usual component work orders. Off by
   default, with the risk next to it. When a test needs it and it is off, Meridian names the switch.
4. The existing run with a new first step (the test agent) and a rule that protects the test. Not a separate pipeline, and not a separate
   pull request for each defect.
5. For each scenario the test agent names one small break in the code that its test must find. Meridian tries it.

## Approaches

| | How | For | Against |
|---|---|---|---|
| **1. The existing run with a new first step (chosen)** | The same run, slots, review, gate, pull request and pages. The first session writes the test; the correction rounds use another agent | One flow to know and to maintain; "Start again", the limits and the pages work at once | The run must know that it is an integration run in a few places |
| 2. A separate test pipeline | New states, new pages, new limits | The coding run does not change | A second copy of the review, the gate and the publish step |
| 3. The test in one pull request, each defect in its own | The test agent stops at a red test; Meridian makes a work order for each defect | Small pull requests | A red test cannot be merged, so its pull request waits; much more for the owner to merge |

## Facts from the code

- `queue_orders` gives an integration work order no repo, and `to_start` leaves it out. An integration entry is already in a wave, with
  its waits computed.
- The `proof` of a component work order points into the low-level TDD. The `proof` of an integration work order points to scenarios in the
  same plan, and `brief_parts` looks only in the parent document.
- `work_order_section` finds only a section with `builds`, and an integration work order has none. So `read_brief` stops on an assertion,
  and `work_orders()` gives an empty set: the poll would mark each waiting or open integration run as "left the plan". The plan's checks
  are read from `plan-summary`, and here they are in `integration-summary`. All three must know the integration plan.
- At the cap of 5 rounds a run does not fail. The pull request opens, and its text lists the findings that are still open.
- After the pull request, the gate of a fix round runs only in a repo without CI. A run with a pull request cannot stop or start again.
- Fix rounds 1 and 2 resume the coding session. Here that is the session of the test agent, so a correction must not resume it.
- The red proof runs a test on the code before the change and expects red. Here the code exists before the test, so a good test is green
  there. The red proof cannot be used. The planted bugs only touch changed lines, and an integration run often changes no code.
- `Outcome` "stopped" raises a design gap as a blocking question on the parent document. The owner answers it, presses "Start again", and
  the brief has the answer. The review loop can end only in `pr_open` or `failed`.
- The sandbox closes local ports and Unix sockets by Meridian's own settings. Tested on this Mac, 2026-12-29, with `srt` 0.0.83: with
  `allowLocalBinding` and the Docker socket in `allowUnixSockets`, a command starts PostgreSQL in Docker, uses it and stops it.
- `~/.docker` is not readable in a run. Docker then works with `DOCKER_HOST`, but `docker compose` is "unknown command". With a
  `DOCKER_CONFIG` folder of Meridian that links to the Compose program, it works (tested).
- On Linux the sandbox cannot permit one socket, only all of them, and each command has its own `localhost`.
- Two runs both have a clone in a folder named `repo`. Compose takes the project name from the folder, so both runs would use the same
  containers.

## Design

### 1. Which integration work orders start

Changed by `2026-12-30-one-repo-integration-orders-design.md` (MERIDIAN-299): the components of the work order decide, not the system.

An integration work order has a repo when the TDD's system has exactly one repo in Systems, and each component of the TDD is in it.
Then it is an order like the others: `to_start`, the ticket rule, the check command rule and the barrier of the wave are the same. It
starts as tier `standard`.

In each other case it is built by hand, and the page gives the reason: "built by hand: the system has more than one repo". When a
component has no repo for another reason, the existing text of that reason shows. An integration work order that is built by hand never
keeps the component work orders of its wave from starting.

"Next step" on the Projects page says "Build IWO-… by hand" only for an order without a repo.

### 2. The flow of an integration run

```
test agent writes the test ─► Meridian runs it ─► green ─► Meridian tries each break ─► review ─► gate ─► pull request
        ▲                          │ red                        │ test stays green
        │                          ▼                            │
        │                    correction agent                   │
        │                    corrects the code, test again      │
        └── dispute: the owner decides ◄──┘                     │
        └───────────────────────────────────────────────────────┘
```

No new run state. The test agent works in `coding`; the scenario step shows as `review`; the correction agent works in `fixing`. The
line under the tag says what goes on: "the test agent", "the scenarios run", "corrects the code · round 1 of 5".

**An integration run is a run whose component is `integration`.** One small part gives what differs: the first prompt and its report
form, who takes a finding, which files are protected, and which proof the gate uses. The other parts ask it, and do not test the
component name themselves.

### 3. The test agent

A new session with its own prompt. It gets the brief and the clone. It did not write the code, and it is told so.

The brief of an integration run has:

- the work order, and each scenario of `proof` in full, from the same plan;
- the key flows that each scenario names, from the TDD, and the criteria that it names, from the FRD;
- the Integration Summary: the goal, the environment and the checks;
- the decisions in force for the whole TDD, not for one component;
- the folder `record` with the parent documents, as today, and the low-level TDDs of the components in the scenarios.

Its rules:

- One test for each scenario, through the real entry of the system, with each component in `components` real. A stand-in is permitted
  only for something outside the system, such as a payment provider or a model provider.
- The expected value comes from the scenario. It never comes from what the code does now.
- A red test is a good result. It does not change the test to get green, and it does not correct the code.
- It changes only test files and what they need: test data, a Compose file for tests, development dependencies.
- Services: Compose or Testcontainers, on a free port that Docker chooses, never a fixed port. It uses no database or service that
  already runs on the machine, and it stops what it starts.

It answers with the same report as a coding run (`tests`: scenario, path, name, command). For each test it also says if the test needs
Docker or local services. And it gives one break for each scenario: `scenario`, `path`, `old`, `new` and `why`.

Code checks the report before Meridian accepts it. A problem goes back to the agent, as today:

- each scenario has a test, and its file is in the last commit;
- the commits of this session change only files that are for tests. A file is for tests when it is a test (`is_test`), when a folder or
  a file name says so (the words test, tests, testing, testutil, testutils, e2e, fixture, fixtures, mock or mocks as a part of the name,
  or `conftest.py`), or when it is a Compose file, a configuration file (`is_config`), a configuration or set-up file of a test
  runner, a package manifest or a lock file. Each other file is part of the product, in each format: SQL, a schema, a template, `application.yml`;
- each scenario has one break. Its `path` is a file of the product, in any format (not a file that is for tests),
  `old` is in that file exactly once, and `new` is different.

The files that the test agent committed are the **protected files** of the run: the tests, their data, the Compose file and the
configuration and set-up files of test runners, because a changed retry count or ignore list can hide a red test. Package manifests, lock files and
other configuration files (`is_config`) are not protected, because a correction or a merge of the base branch can need them. The existing
"weakened check" findings watch the configuration files.

**On "Start again"** the test agent gets a session only when it has work: no accepted report yet, an answer of the owner, or an open
finding of its own. Its brief lists only its own findings. Else the run goes on with the scenario step.

### 4. The scenario step

A new part, separate from the agents. It gets the tests, the breaks and the head, and it gives findings. This is the "where the test
runs" part. It runs in the sandbox of the run.

1. When a test needs Docker or local services and the run does not have them now, the run ends as failed with the text of part 8. A
   missing database must never look like a defect in the code.
2. It runs the command of each test. Red gives an Important finding with the scenario and the end of the output. When a test is red, the
   breaks wait.
3. When all are green, it tries each break: it changes `old` to `new` in the clone, runs the test of that scenario, and puts the clone
   back (`lent`, as the planted bugs do; a separate copy has no installed dependencies). The limit is that of the red proof: 3 times the
   green run, plus 5 minutes. Red, or no end in time, is right. Green gives an Important finding: "The test of SYS-… passes also with
   this change, so it does not prove the scenario."
4. A break whose `old` text is not in the file any more, because a correction changed it, is a finding for the test agent: give a new
   break.

A break that does not compile makes each test red and proves nothing. Code cannot see the difference in each language, so the reviewer
gets each break with the end of its output, and judges if the test failed for the reason that the scenario names.

The step runs before the review. It runs again in the gate when the head is another one, and in each fix round after the pull request
before the push, also in a repo with CI: CI does not try the breaks.

### 5. Who takes a finding

| Finding | Agent |
|---|---|
| A scenario test is red | correction agent |
| A test passes with its break, or a break is not valid any more | test agent |
| Another finding on a protected file | test agent |
| Any other finding | correction agent |
| An owner's note (it never names a file) | test agent when the run changed no product code, else correction agent |

Some findings name no file. Example: the type check of the gate fails on a line of the new test. So an agent can also answer
"this one is for the other agent", one time for each finding. Meridian then gives it to the other agent.

A round is the work of one agent. When both have findings, the test agent goes first, because a correction needs a correct test. The cap
of 5 rounds is for both agents together. The tier rule stays: rounds 1 and 2 resume a session, and from round 3 each round is a new
session one tier higher. An agent never resumes the session of the other one. The first round of the correction agent is a new session
that reads the brief.

**The test agent in a round** can change the protected files and add new ones. The code check on the files that are for tests is the same.

**The correction agent in a round** can change product code and add new tests. It cannot change, move or delete a protected file. Code
compares these files with the start of its session (after a merge of the base branch). A difference goes back to it as a problem, as
other report problems do. If the difference stays, the round fails, Meridian puts the clone back to the start of the round, and nothing
is pushed.

### 6. A dispute about the test

When the correction agent disputes a red scenario test, the run stops. Meridian raises a blocking question on the TDD, the same way as a
design gap. The question has the scenario, what the test expects, what the code does, and the evidence of the agent. Example: "SYS-SHOP-02
expects a refund of 20.00. FLOW-SHOP-03 says that the fee of 1.50 is kept. Which one is right?"

The owner answers and presses "Start again". The brief then has the answer. The test agent reads it first: it corrects the test, or it
leaves the test as it is. Then the scenario step runs. If the test is still red, the finding is open again with the owner's answer in it,
and the correction agent cannot dispute this scenario a second time. When the answer changes the TDD or the plan, the existing rules for
a queue that is out of date apply.

After the pull request the run does not stop. The dispute stays on the pull request page, where the owner accepts it or keeps the finding,
as for other disputes today.

A dispute of another finding goes the way that it goes today.

### 7. Review, gate and pull request

- **Review.** The reviewer gets three more questions for an integration run. Is each component of the scenario real? Does the expected
  value come from the scenario? Does the break change what the scenario is about, and did the test fail for that reason?
- **Gate.** The scenario step replaces the red proof. The check command, the plan's checks, the scans and the planted bugs stay. The
  planted bugs see only corrected lines, so there are none when no code changed.
- **Pull request.** The body has one more part when the test found defects: each red scenario, and the commit that corrected it. The
  owner sees at once that this pull request also changes code.
- **After the pull request**, a fix round follows the table of part 5 and the protection rule.

### 8. Docker and local services in runs

A new key `local_services` in `[development]`, default `false`, with the switch "Docker and local services in runs" on the Settings page.
It is for the coding sessions, the reviewers and the gate of each run.

The text next to it: "Runs can then use Docker and each program that listens on this machine, for example a database. With Docker, an
agent can read, change and delete each file of this account, also Meridian's keys. Use it only for repos you trust. The switch goes on
only when no run works. Only on macOS."

- **On:** the commands of a run get local ports and the Docker socket. Meridian finds the socket with `docker context inspect`, and sets
  `DOCKER_HOST` and its own `DOCKER_CONFIG` with the Compose program, without the owner's sign-in data. A private image therefore cannot be
  pulled in a run. When Docker is not there or does not answer, the runs get only the local ports.
- **The switch goes on only when no run works,** as for the app tests: an agent that has local ports can reach the settings API, and it
  could open its own sandbox. It can go off at each time; the next session or check has the new setting.
- **On Linux** a save with the switch on is refused, with the reason.
- **The brief says what a run has:** "Docker: yes", "Docker: no", "Local services: no". The report gets a new status `needs_services`,
  with one sentence about what is missing, for a proof scenario that has no real test without it. The run then ends as failed with: "SYS-…
  needs PostgreSQL. Switch on 'Docker and local services in runs' on the Settings page, then press Start again." When the switch is on and
  Docker does not answer, the line says to start Docker. The status is for each coding run, not only for an integration run.
- **Clean-up.** Each run has its own Compose project name (`COMPOSE_PROJECT_NAME`), so two runs do not share containers. When a run stops
  to work, for each reason, and at the start of Meridian for runs that were cut, Meridian removes the containers, networks and volumes of
  that project, and the images that Compose built for it: else the old code can run in the image of the new code. Testcontainers removes
  its own. Pulled images stay, because the next run uses them.

Tradewind needs one new option for this: `BuiltinTools.allow_unix_sockets`, a list of socket paths that a sandboxed command can use. It
knows nothing about Docker. This is a separate, small pull request, and then a new Tradewind version.

### 9. Failures

| Case | What happens |
|---|---|
| The test agent finds that the design does not say what a scenario needs | `design_gap`, a question on the TDD, as today |
| A test is green in one run and red in another | A red run is a finding. The correction agent shows with evidence that the test is not stable, which is a dispute: the owner sees it |
| 5 rounds, and a scenario is still red, or a break is still not found | As today at the cap: the pull request opens with the verdict "has issues", and names the scenario |
| Meridian stops during the scenario step | The existing marker puts the clone back, and "Start again" goes on |

## Tests

- Unit: which orders start (one repo, two repos, a component in another repo); who takes a finding; the report checks (product code
  changed, a break that is not there, or there two times); that an integration run is not "left the plan"; the socket and the texts of the switch.
- Integration, with a scripted agent and a real clone: green at once; red, corrected, green; a break that the test does not find; a
  correction that changes a protected file; a finding for the other agent; a dispute, an answer, "Start again", and the test still red;
  `needs_services` with the switch off; the switch off during a run; a fix round after the pull request in a repo with CI.
- Live sandbox: with the switch on, a command starts PostgreSQL with Compose, a test uses it, and after the run no container, network or
  volume of the run is left. With the switch off, both are refused.
- Live session: one integration run on a small repo with two modules and a planted defect between them, from the start to the pull request.
- The app tests of the portal: the switch, and an integration work order in a wave. Each page change is checked on a screenshot.

The RUNBOOK gets the new flow, the switch with its risk, and the corrected lines about Docker and `localhost`.

## Known limits

- With the switch on, an agent can start a container with plain `docker run`. Meridian does not know that it belongs to the run, so it can
  stay. The prompt forbids it.
- With the switch on, a run reaches each database on this machine, also Meridian's own. The prompt forbids it; the sandbox does not.
- Three or more commands run for each scenario: the test, its break, and both again when the head changes. A slow start of services costs
  that time each time.

## Left to the builder

The names and places of the new parts, the exact words of the prompts, the storage of the breaks, of the protected files and of the second
session, and the order of the pull requests. Each pull request starts from `main` and can be merged alone.
