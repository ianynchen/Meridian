# Start the real app on main after each wave (MERIDIAN-293)

Date: 2026-12-30. Status: approved by the owner on 2026-12-30.

## Why

Each pull request is green alone, but nobody starts the app that they make together. Example: Orders and Billing merge in wave 1, and
both use port 8080. All tests are green, and the app stops at start. In the Fagan project such a merge broke each image build for
three days (`docs/research/software-factories.md`, idea 2). Meridian runs the check command on `main` before each coding run, but that
command is usually lint and tests. After the last wave nothing checks `main`.

## What we want

After each wave, also the last one, Meridian runs the **start command** of each repo that the wave changed, on the present `main`.

- Green: the next wave starts by itself, as today.
- Red: the next wave does not start. The owner sees the reason and the output, repairs `main` and presses "Check again", or presses
  "Continue without the check".

## Not in this version

- Browser scenarios. They are unstable; the start command of a repo can call one URL.
- An agent that repairs `main` (way C of the talk). It can come later on top of this.
- The result of CI on `main` as a second source. It can come later.
- The launch of an iPhone, Android or Mac app. Its repo gets no proposal for a start command.
- A new Grafana panel. The metric is there (see "Metrics").

## Approaches

1. **A start check of its own (chosen by the owner, 2026-12-30).** One run for each wave and repo, also after the last wave; one place
   for the failure. Cost: a new stored result and a new part on the Plans page.
2. Put the start command in the check command. Almost no code, and it acts before the merge. But it runs in each fix round, one broken
   `main` fails each work order of the wave, and nothing runs after the last wave.
3. Read the result of CI on `main`. The usual way when a repo has such a CI job. A repo without one gets nothing.

## The start command

- One shell line for each repo, next to the check command, on the system's page. It is optional. A repo with none (a library) has no
  start check, and its waves go on as today.
- It must end by itself: exit 0 means "the app started". Example with Compose:
  `docker compose up --build --wait && curl -fsS --retry 30 --retry-delay 1 --retry-all-errors http://localhost:8080/health`. Example without:
  `npm ci && npm run build && (npm start & curl -fsS --retry 30 --retry-delay 1 --retry-all-errors http://localhost:4000/)`.
  Meridian stops what the command leaves: its process group, as for a check, and the containers of its Compose project.
- The agent turn that proposes the check command (`check-propose`) proposes the start command too, from the same files, plus the
  Compose file and the `Dockerfile` at the root. It proposes nothing when no file shows how to start the app. Only the owner confirms
  it, in the same form and with the same press. A later proposal never changes it. A new repo URL clears it.
- A stored proposal from before this version has no start command. The next scan of that repo then asks the agent again, also when its
  files did not change. Until that scan the owner types the line.

## When it runs

A pure function in a new module `development/startcheck.py` decides it from the rows:

- **The barrier is open** when no wave holds, or when no work order of the lowest wave that holds has a run. In the middle of a wave no
  repo is due, and nothing here changes the button or the Projects page. Example: WO-1 of wave 1 is merged, and a new plan adds WO-2 to
  wave 1. WO-2 starts as today, and the check comes after it.
- With the barrier open, a repo is **due** when it has a start command and one of these is true:
  - its last start check for this TDD is `interrupted`;
  - a run of this TDD in this repo was merged after the confirmation of the start command and after its last start check was made
    (`created_at`, decided in the build).
- The confirmation time counts, so a new start command does not start a check for each finished TDD. It changes only when the start
  command changes, not when the owner changes only the check command.

The poll and the end of a pull request (`_step`) make a `waiting` check for each due repo, also after the last wave. A paused TDD makes
none. Meridian runs one check at a time, the oldest first: two apps can use the same port. A start check does not take a slot of the
coding runs.

"Start wave N" is off, with the first of these reasons, after the present ones that are about the whole queue:

| State | Reason |
|---|---|
| red | "shop does not start on main (abc1234)" (a `Step`: the owner acts) |
| due, waiting or running | "Meridian starts shop on main first" |
| a ticket is done, but its pull request has no end yet, in a repo with a start command | "The pull request of WO-1 is not merged or closed yet" |

Decided in the build: red is first, because the owner can repair that repo while another check runs. The third reason is new: the ticket is
completed before the run is `merged`, and without it the next wave could start with no check.

The reasons of a red check hold only while the repo has a start command. When the owner clears the command, the hold ends.

## How it runs

- A new clone of the repo's branch in its own run folder under `work_dir`, with the id of the check. It uses `Workspaces.prepare`, the
  sandbox (`srt`), `allowed_domains`, the environment and the time limit of `code` (60 minutes by default), as the check on the base
  commit does. `basecheck.py` has this code; the common part becomes one function that both use. `Workspaces` needs only `id`,
  `base_ref`, `base_sha` and `branch` of a run, so it takes a small protocol and not `DevRunRow`.
- Before the command, Meridian tries the port of each local address that it calls (`http://localhost:8080/health`, or `localhost:8080/health`
  with a port and no scheme). The value of a variable (`API_URL=http://localhost:8000`) is no call. When a program already takes
  a connection there, the check is red with that reason, and the command does not run. Otherwise the `curl` could read the answer of the other
  program, and an app that does not start would be green. Meridian's own portal (3000) and API (8000) are such programs.
- After a red check with Docker, Meridian adds the last 40 lines of each container of that project (`docker compose logs`) to the output: `--wait` says only
  that a container stopped, not why. After the time limit the output is kept too.
- After the end, also after an error, Meridian removes the containers of the check and deletes its folder. The next start of Meridian does
  this for a check that a hard stop left.
- Docker and local ports come only from the present switch "Docker and local services in runs". With the switch off, most apps cannot
  open a port (a C# or Gradle repo has local ports always). A red check that had no local ports adds to its reason: "Docker and local services in runs is off (Settings)."
- While a start check runs, the switches for app tests and for local services cannot go on, as with a coding run: the command can reach
  the settings API.
- No secret goes to the command. An app that needs a real key at start needs a development configuration in the repo.

## What is stored

Migration 0060:

- `repo`: `start_command`, `start_confirmed_at`.
- `start_check`: `id`, `tdd_id` (of `dev_queue`, cascade), `repo_id`, `state` (`waiting`, `running`, `passed`, `red`, `skipped`, `interrupted`), `sha`,
  `reason` (one clean line), `output` (cleaned: the last 40 lines of the command, and after a red check the last 40 lines of each container), `actor` (who started it),
  `skipped_by`, `created_at` (the rule for "due" uses it), `started_at`, `ended_at`.

A check that could not run (no `srt`, the clone failed) is `red` with that reason. A stop of Meridian makes a running check
`interrupted`; the repo is due again, so the next poll starts it. A `waiting` check stays. Decided in the build: a check whose repo or start
command is gone when it begins is `interrupted` too; with no start command nothing is due and nothing holds.

## What the owner sees

- **Plans page**, near "Start wave N": one line for each repo with a start check: "shop starts on main (abc1234)", "Meridian starts shop on
  main", "shop does not start on main (abc1234): exit 1", or "shop: continued without the start check". A red line opens the output and has
  two buttons:
  - **Check again:** a new clone of the present `main`, the present start command.
  - **Continue without the check:** the check becomes `skipped`, and the next wave can start. It is valid until Meridian
    records the next merge of a pull request of this TDD in this repo. The row keeps who pressed it.
  The page reads on while a check runs.
- **Projects page:** a red check is the next step of the project, also after the last wave: "Repair main: shop does not start". While a
  check is due, waits or runs, the project shows no step for the owner. A project is not "done" while its last start check is due, waits,
  runs or is red. "Continue without the check" makes it done.
- **System's page:** the form "Check command" gets a second field, "Start command (optional)".

The UI work goes through impeccable, with a rendered check of each state at 390 and 1280 pixels.

## Metrics

Each start check is one trace, with one log line at its end. One counter by result (`passed`, `red`) and one duration, made as the
present development metrics are made.

## Parts

| Part | Does |
|---|---|
| `development/startcheck.py` (new) | pure: which repos are due, and why the next wave waits |
| `development/standing.py`, `projects/ready.py`, `projects/progress.py` | the state of the checks for the Projects page |
| `development/basecheck.py` | runs one command on a base commit in the sandbox (shared) |
| `development/startrun.py` (new) | one start check from its row to its result: clone, command, clean-up |
| `development/service.py` | starts due checks in `_step`; the two presses; gives the reason to `start_reason` |
| store, migration 0060 | the rows |
| `check_propose` and its prompts, `systems/check_files.py` | the proposal |
| `systems/repos.py`, API, web | the form, the lines and the buttons |

## Recorded, not designed now

- Another TDD's run uses the same port at the same time: the check is red. "Check again" repairs it. When the port is in a variable, a
  script or only the Compose file, Meridian does not see that it is in use, and the check can be green.
- Two TDDs change the same repo: each has its own start check of the same `main`.
- An app can start and stop some seconds later. The start command decides how long it looks.

## Tests

- Unit: due or not (merged before and after the last check, before and after the confirmation, a repo with no command, the middle of a
  wave, after the last wave, interrupted, a work order added to a wave that has merges); the reasons; the next step on the Projects page.
- Integration, real database and a fake sandbox: a wave ends, the check is green, the next wave starts in the same service; red holds it;
  "Check again" and "Continue without the check"; a restart in the middle; the last wave.
- Real `srt`: one small HTTP app, started without Docker and with Compose, that is green; the same app with a port that is in use is
  red; no container, process or folder stays. Local only, not in CI.
- One proposal with a real agent on a repo with a Compose file. Local only, not in CI.
