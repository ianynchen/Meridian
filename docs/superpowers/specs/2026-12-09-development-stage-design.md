# The development stage: code, review, pull request, merge

Status: approved by the owner, 2026-12-09 (with option A for readiness: a wave is a barrier;
values: 2 runs at the same time, Haiku/Sonnet/Opus by tier, coding session 60 min and 400 tool
calls). Builder check done (27 findings, fixed). Parent ticket MERIDIAN-149; build steps 0–7 are
MERIDIAN-150 to MERIDIAN-157, linked by blocked-by. Separate tickets: MERIDIAN-158 (integration
work orders), MERIDIAN-159 (Sextant diff gate), MERIDIAN-160 (threat-model criterion), MERIDIAN-161
(borrow later). Research:
[coding-and-review.md](../../research/coding-and-review.md). Decision record: DEC-0026 (accepted: the
owner's ruling of 2026-12-09) supersedes DEC-0002, FR-4.4, and part of DEC-0018.

## Why

Meridian ends today at tickets: a ratified plan gives a work queue, and "Make tickets" puts each
work order in Plane or GitHub. The code is then written outside Meridian. DEC-0002 gave that work
to Waypoint. The owner's ruling (2026-12-09): "Forget about waypoint. Everything happens in
Meridian: coding, code review, PR review, all the way until merge."

The record stays in Meridian. A work order already says what to build (`builds`), what it must
not break (`keeps`), how to prove it (`proof`: integration scenarios, each citing the FRD
requirements and acceptance criteria it covers) and what it waits on (`depends_on`). The
guidance already says "one work order is one session of a coding agent and one pull request".
This spec adds the session, the reviews, the pull request and the merge.

## Owner decisions (2026-12-09)

1. **Meridian starts the coding agent.** Waypoint is out of the flow.
2. **Start by wave (B).** The owner presses "Start" on a wave. Meridian runs its work orders at
   the same time, up to a limit. When a merge makes later work orders ready, they start without a
   second press. The limit: **proposed 2, the owner confirms** (no limit is set without the
   owner).
3. **Design gaps (C).** A gap inside the component: the agent decides and records its call in the
   PR. A gap that touches another component, a contract or a failure path: the work order stops,
   and a blocking item goes to the low-level TDD.
4. **Review before the PR**, as superpowers does it: a review of the work order's change against
   its spec and for quality, with a fix loop. Then a gate: the repo's own checks, a secret scan, a
   dependency audit and a static security scan.
5. **PR review: find, verify, rank** (Anthropic). Narrow reviewers chosen by the risk of the
   change. Each finding needs proof. Severities: **Important, Nit, Pre-existing**.
6. **Fix or dispute.** The agent fixes, or disputes with evidence. The default is to fix. The
   agent also fixes red CI and merge conflicts. The reviewer answers each dispute one time. A
   finding still open goes to the owner at the merge.
7. **Verdict by code:** "passes" or "has issues".
8. **The owner merges** from a Meridian page (A): press "Merge"; Meridian merges through the
   GitHub API, closes the ticket and makes dependent work orders ready.
9. **Model by tier.** Each work order has a tier: small, standard or complex. A settings table
   maps each tier to a Claude model (proposed: Haiku, Sonnet, Opus). The plan agent judges how much
   is left to work out and gives the tier with its reason; the owner can change it (owner,
   2026-12-10; it replaces a rule by code, see "The tier").
10. **Reviewers use another Claude model (B),** not another family. My rule, for the owner to
    correct: one tier above the coder's current tier, never below Sonnet; Opus-coded work gets a
    fresh Opus reviewer.
11. **Fix loop:** a cap of 5 rounds; rounds 1–2 on the first agent; rounds 3–5 on a fresh agent one
    tier up. The same rule for the loop before the PR and the loop after the PR review, with
    separate counters. No mid-loop question to the owner (the "same root cause twice, ask" rule is
    for how we build Meridian, not for Meridian's product loop).
12. **Adopt now from Anthropic:** least privilege enforced by code; the agent also owns red CI and
    conflicts; deterministic security scans as findings; a full audit trail.
13. **Borrow later** (not in this spec): shadow mode; risk tiers with auto-approve and sampled
    review; a seeded-bug set to measure reviewers; retrieval over past findings, incidents and
    decisions; a VM and egress allowlist (MERIDIAN-142). **Own ticket:** a threat-model criterion
    (MITRE ATT&CK) in the TDD review. **Not taken:** DAST.

## Goals

1. From the Plans page, the owner starts a wave; each ready work order gets a coding run in its
   own clone of its repo, on its tier's model, test first.
2. Before a PR exists, the change passes a review loop and the gate, or reaches the cap with its
   open findings recorded.
3. Meridian pushes the branch, opens the PR, and links it on the ticket.
4. The PR gets a find-verify-rank review; the agent fixes or disputes; each new head gets a
   review of what changed; red CI and conflicts go back to the agent.
5. Code computes the verdict on every head. The PR shows it as a commit status and one summary
   comment.
6. The owner reads one page per work order (brief, guided walk, findings with history, audit
   trail) and merges from it. After the merge, the ticket closes and dependent work orders start.
7. Each finding's outcome and each run's start and finish tier are recorded for later measures.

## Non-goals

- Integration work orders (`integration-work-orders`). They span repos; they keep their tickets
  and are built by hand for now. Own ticket.
- GitLab and other code hosts (GitHub only).
- Webhooks, a GitHub App, a VM (MERIDIAN-142). Meridian polls.
- The Sextant diff gate at PR time (DEC-0002's consequence). Own ticket.
- Repos in an ecosystem the scan cannot install (no `uv` and no Maven/Gradle): the repo's check
  command still runs, but the dependency audit is skipped and says so.
- Measures over the outcome records (later, with the seeded-bug set).

## Anti-goals

- The agent pushes, merges, approves, force-pushes, deletes a branch or touches the base branch.
- The agent, or code the agent wrote, reads Meridian's config, tokens, the owner's SSH keys or
  other credentials.
- A merge of a head the owner did not see on the page.
- A finding without proof reaches the owner.
- The agent lowers the repo's own checks and nobody sees it.
- A ticket or PR text becomes the record. Meridian stays the record.

## Approaches

One sensible way; the others are ruled out:
- *Waypoint runs the code work (DEC-0002):* ruled out by the owner. DEC-0002's cost reason is gone:
  Meridian also runs on the owner's machine, on the owner's subscription, through Tradewind.
- *A coding agent with only Meridian's own narrow tools (read, write, run checks; no shell):*
  stronger isolation, but the agent cannot run one test, read a stack trace from a command, or
  install a dependency it adds. Industry practice (Claude Code, Anthropic's internal flow, gstack)
  is a shell inside a sandbox. Chosen: Claude Code's built-in tools with its Bash sandbox, a
  credential-free environment, and Tradewind policy rules (below).
- *A different model family for reviewers:* not taken (owner, B).

## The flow of one work order

```
waiting → ready → coding ⇄ review (≤5 rounds) → gate → pr_open → pr_review ⇄ fixing (≤5 rounds)
        → passes | has_issues → merged
any active state → stopped (design gap, left the plan) | failed (error, one line) | interrupted
pr_open and later → closed (the owner closed the PR)
```

The diagram is the whole design. The states built in MERIDIAN-153 are `waiting`, `coding`,
`coded`, `stopped`, `failed` and `interrupted`. `ready` is not a state (see below). The review,
`pr_*` and `merged` states come with MERIDIAN-154 and later.

- **The states as built (MERIDIAN-153).** A run is `waiting` for a slot (the `parallel` limit, or a
  pause), then `coding`. A finished session is `coded`: the commits are there and the run "waits
  for the review". MERIDIAN-154 takes a `coded` run. Then `stopped` (design gap, left the plan),
  `failed`, `interrupted`, `merged` and `closed`. There is no `ready` state: readiness is code
  that decides whether "Start wave N" is on.
- **ready** (a check in code, not a state; owner, 2026-12-09, option A: **a wave is a barrier**): every work order of the
  earlier waves of the TDD's queue is merged or done outside Meridian; the repo has a confirmed
  check command, a GitHub token exists for the repo's host, the repo URL is an SSH URL, and the
  work queue is not out of date. So "Start wave N" is offered only for N = the lowest wave with a
  work order not yet merged or done; later waves then start by themselves as each wave completes.
  The cost the owner accepted: one slow PR holds back the whole next wave. An integration work
  order (built by hand) completes its wave when its ticket reads `done`.
- **"Done" without Meridian.** A work order whose ticket reads `done` (`read_status`: the ticket was
  closed, for example because the PR was merged on GitHub or the work was built by hand before
  this stage existed) counts as merged for the readiness rule. The Plans page shows it as "done
  outside Meridian".
- Before the first session of a run, the repo's check command must be green on the base commit; a red
  one makes the run `failed` (MERIDIAN-184, `2026-12-16-red-before-coding-design.md`).
- A `stopped`, `failed` or `interrupted` run shows "Start again" on the Plans page. It continues in
  the same clone and branch, with a brief rebuilt from the current record (below).
- **A slot** (of the `parallel` limit) is held while any agent session of the run is active: the
  coder, a reviewer, a lens, the verifier, a dispute answer or the review-brief turn. A run that
  waits on CI, on the owner or on the low-level TDD holds no slot.
- **The queue changes during a run.** A rebuild or a new plan revision does not touch a running
  run: it keeps the plan revision it started from. When the work order is gone from the plan's
  latest revision, the run becomes `stopped` ("left the plan") and its PR gets a comment; the owner
  closes it. When the work order changed, the work order page shows "The work order changed
  (plan revision <n>)" and the owner decides (merge, add a note, or close). "Start wave" is off
  while the queue is out of date, as "Make tickets" is.
- `passes` and `has_issues` are not final: a new head, a new CI result or an owner note computes
  them again.

## Data (the next free migration number)

- `dev_run` (the columns of the build are in migration 0039): `id`, `tdd_id`, `plan_id`, `plan_revision_id`, `work_order`, `repo_id`, `branch`
  (`meridian/<work-order-id lower case>`), `base_ref`, `base_sha`, `head_sha`, `state`,
  `tier_start`, `tier_now`, `rounds_pre`, `rounds_post`, `pr_number`, `pr_url`, `verdict`,
  `verdict_sha`, `verdict_reasons` (jsonb), `stop_reason`, `error`, `started_at`, `ended_at`,
  `merged_by`, `merged_at`. Unique (`tdd_id`, `plan_id`, `work_order`) for a run that is not
  `merged` or `closed`.
- `dev_finding`: `id`, `run_id`, `stage` (`pre_pr`, `pr`), `source` (`reviewer:<lens>`, `gate:<tool>`,
  `ci`, `conflict`, `weakened-check`, `owner`), `severity` (`important`, `nit`, `pre_existing`),
  `path`, `line`, `quote`, `scenario`, `state` (`open`, `fixed`, `disputed`, `dispute_accepted`,
  `dispute_rejected`, `overruled`, `dropped`), `raised_sha`, `closed_sha`.
- `dev_event`: the audit trail, append-only: `run_id`, `at`, `actor` (`agent:<model>`,
  `meridian`, `human:<operator>`), `kind` (built in MERIDIAN-153: `started`, `commit`, `refused`, `coded`, `stopped`, `failed`, `interrupted`, `again`; later: `push`, `review`, `finding`, `fix`,
  `dispute`, `dispute_answer`, `gate`, `ci`, `verdict`, `pr_opened`, `note`, `merged`, `closed`,
  `stopped`, `tier_bump`), `sha`, `detail` (jsonb, no secret).
- `system_repo` gets `check_command` (text), `check_proposed` (text, from the scan), `has_ci`
  (bool), `check_confirmed_at`.
- `dev_queue`: one row per TDD while its development is started: `tdd_id`, `started_from_wave`,
  `paused` (bool).
- `work_queue_entry` has `tier`, `tier_reason` and `tier_set` (migration 0038, MERIDIAN-152);
  `dev_run.tier_start` comes from `tier`.

## Settings (`meridian.toml`, edited on the settings page as other keys are)

```toml
[development]
parallel = 2                      # proposed; the owner confirms
work_dir = "~/meridian-work"      # clones; refused inside a git repo
allowed_domains = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org",
                   "repo.maven.apache.org", "services.gradle.org", "plugins.gradle.org"]

[development.coder]               # each tier names a profile of [agents.profiles]
small = "haiku"
standard = "sonnet"
complex = "opus"
```

`[development]` is edited in `meridian.toml` only; the settings page keeps it when it saves.
The profiles are proposals; the owner sets them. A profile already holds a backend, a model and an
effort, so a tier needs no new kind of profile: a coding session names the profile of its tier (the
first design had a `models` table inside one profile). The cap of 5 rounds and the bump after round 2 are
constants (owner rule), not settings. The `code` limits (time cap and tool-call cap) are set by the
owner; proposed: 60 min and 400 tool calls.

## Part 1 — the coding run and the review before the PR

**The check command.** The scan already clones each repo. After a scan, a short agent turn (no
tools; input: the README, the CI files under `.github/workflows/`, `CLAUDE.md`, `AGENTS.md`, the
`Makefile` and `pyproject.toml`/`package.json` scripts, read by code) proposes one command that
installs and runs the repo's checks (example: `uv sync --frozen && uv run pytest -q && uv run ruff
check .`) and whether the repo has CI. The Systems page shows the proposal; the owner edits it and
confirms. A repo with no confirmed check command makes its work orders wait ("Confirm the check
command of <repo>"). The plan's own `checks` (v27 `plan-summary.checks`: "the commands that must
pass in the repository after each work order") run in the gate after the check command.

**The tier** (owner, 2026-12-10). Declaration v28 adds to each work order of a component plan
`tier` (`small`, `standard`, `complex`, `required: false`) and `tier_reason` (text). The plan agent
fills both. It judges how much the coding agent must still work out, not the size:
- `standard` is the default: the low-level TDD settles what to build.
- `complex`: the way to build it is still open, or it changes a contract that existing code calls,
  or its correct result depends on timing or on recovery.
- `small`: a mechanical change in one place, with nothing to decide.

The tier control is off while the work order has a run that is not `merged` or `closed`: the
route answers 409 "The run has started". A work order with no tier (an older plan) is `standard`. An integration work order is built by hand
and has no tier. The Plans page shows the tier and its reason, and the owner can change it before
the run starts; a rebuild of the queue keeps the owner's choice.

Why code does not set it: the first rule raised a work order to `complex` when it builds a contract
detail or a data entity, or a flow with a failure path. On the 30 work orders of the three trial
plans it raised all 30. The rule above gave 2 small, 19 standard and 9 complex, and a second run
changed 1 of 30. It follows superpowers and Compound Engineering, where the agent that holds the
plan judges each task by how much the plan leaves open (`docs/research/coding-and-review.md`).

**The clones.** Meridian keeps one bare clone per repo in
`work_dir/repos/<repo name>-<first 8 of the repo id>.git` (made on the first run). Before each run
it fetches only the base branch, by the repo's URL, through the SSH agent as the scan does. Each
run gets its own full clone, `git clone --no-hardlinks work_dir/repos/<name>.git
work_dir/runs/<run-id>/repo`, on a new branch from the base commit. `--no-hardlinks` keeps the
agent from writing into an object file that the bare clone shares. So the run's `.git` is inside
the folder the agent may write, and no other run's data is. The commit identity is the owner's
(`user.name` and `user.email` of the global git config), written to the clone's config with
`commit.gpgsign=false`. The agent can write the clone's config, and git runs a program for many
of its keys (hooks, filters, `fsmonitor`, gpg, `uploadpack`). So Meridian names the git folder in
each command of its own (`--git-dir`, `--work-tree`; git never searches for one), still sets
`-c core.hooksPath=/dev/null` and `core.fsmonitor=false`, and reads a clone only when its git
config has only the keys that Meridian and `git clone` write. Else the run fails with "The git
settings of the clone changed." (a repo with submodules, or a tool such as husky that sets
`core.hooksPath`, does this). One lock per repo covers fetch and clone (built in MERIDIAN-153), so two runs of one repo do not
collide on git's lock files. The push takes the same lock (MERIDIAN-154). A repo with an HTTPS URL is refused at Start ("Use an SSH URL for <repo>": the
scan's git has no credential for HTTPS). The run folder stays until the run is `merged` or
`closed`.

**The brief.** Meridian writes the brief to `work_dir/runs/<run-id>/brief.md`, outside the repo
(so it is never committed), from Meridian's record (not from the ticket):
- the work order, each item with one field on a line (`title`, `goal`, `builds`, `follows`, `keeps`,
  `proof`, `no_proof`);
- each `proof` scenario in full (given, input, expected) with the FRD requirements and acceptance
  criteria it cites, their text from the ratified FRD;
- the parts of the low-level TDD that the work order's refs name;
- the rules of the run: test first; one test for each `proof` scenario; commit only; the design-gap
  rule; the report contract;
- the base branch, the repo's confirmed check command and the plan's `checks` (the commands the
  gate runs), so the agent runs the same checks before it reports `done`;
- on "Start again": the answer to the design-gap item and the findings still open.

Beside the brief is the folder `work_dir/runs/<run-id>/record/` with the full low-level TDD, TDD,
FRD and PRD as Markdown. The brief names it, and the system prompt of the session says to find an
id that the brief does not show there. Meridian writes the brief and `record/` again at each start.

The repo's own instruction files (`CLAUDE.md`, `AGENTS.md`) are read from the clone as the agent
finds them. FR-4.2 asks that agents take context from Meridian's record, not from ticket prose;
the brief does this. FR-4.2's "through Meridian's MCP surface" is not needed when Meridian starts
the agent itself; FR-4.2 is amended with this spec.

**The run report.** `work_dir/runs/<run-id>/report.md`: each session appends what it did, the
tests it ran with the command and the output tail, and its status. A fresh agent in rounds 3–5
reads it for what was tried.

**The coding session** (Tradewind, Claude backend, verb `code`):
- Model: the profile that `[development.coder]` names for `tier_now`. `cwd`: the run's clone.
- Built-in tools on for this verb only: `Read`, `Edit`, `Write`, `Glob`, `Grep`, `Bash`. No web
  tools, no MCP servers, no project settings, hooks or plugins (`setting_sources=[]`, as DEC-0018).
- Bash runs in Claude Code's sandbox: `enabled: true`, `failIfUnavailable: true` (else Claude Code
  runs the commands unsandboxed when the sandbox cannot start), `allowUnsandboxedCommands: false`,
  `autoAllowBashIfSandboxed: false`, writes only under `work_dir/runs/<run-id>/`, network only to
  `allowed_domains`.
- Each built-in call goes through Tradewind's policy and the tool-call cap. Claude Code does not ask
  for `Read`, `Glob`, `Grep` or a read-only command such as `ls` (live check, 2026-12-09), so
  Tradewind adds a `PreToolUse` hook that answers "ask". Claude Code also asks to open a host that is
  not in `allowed_domains`; Tradewind always refuses.
- `Edit` and `Write` do not run in the sandbox. Tradewind's floor refuses them outside the run
  folder and in `.git`.
- Read deny rules: `~/.config`, `~/.ssh`, `~/.claude`, `~/.codex`, `~/.aws`, `~/.docker`,
  `~/.npmrc`, `~/.pypirc`, `~/.netrc`, `~/.git-credentials`, `~/.zsh_history`, `~/.bash_history`,
  `~/.kube`, `~/.gnupg`, `~/.pgpass`, the mirror clones, and each other run
  folder that exists when the session starts. (A deny rule on `work_dir` would also deny the run's
  own folder. So a run can read a run that starts later: the same owner's code, no secret.)
- The environment: the SDK starts from Meridian's own environment and can only blank variables,
  so Meridian blanks every variable that is not on an allowlist (`PATH`, `HOME`, `USER`, `LANG`,
  `LC_*`, `TERM`, `TZ`, `TMPDIR`; without `USER` Claude Code does not find its sign-in), then
  sets `GIT_TERMINAL_PROMPT=0` and the caches inside the run folder
  (`UV_CACHE_DIR`, `UV_TOOL_DIR`, `npm_config_cache`, `GRADLE_USER_HOME`, `XDG_CACHE_HOME`, and
  Maven's local repository through `MAVEN_OPTS=-Dmaven.repo.local=…`), and `XDG_CONFIG_HOME`
  in the run folder (else git stops on a `~/.config/git/config` that it may not read). So `git push` and `gh`
  fail even if a rule misses them.
- Policy rules: Bash calls map to the policy's `shell` action kind with the command text; rules
  deny `git push`, `git merge`, `git rebase`, `git reset --hard`, `git branch -d/-D`, `git config`,
  `git checkout <base>` and `gh`, with the reason in the record. (An amended pushed commit is
  caught at push time, below.)
- Tradewind change (its own ticket, blocks the coding session): a session option that turns on a
  named list of built-in tools and passes `SandboxSettings` and read deny rules to the Claude
  backend (today it always sets `tools=[]`, `claude_backend.py:1042`), and maps `Bash` to the
  `shell` action kind (today every non-web tool is `caller_tool`, `claude_backend.py:792-796`).
- Meridian's engine change: `AgentEngine.open_session` takes a `cwd`, a profile, the built-in tool list
  and the sandbox options for the development verbs; the verbs (`code`, `code-review`,
  `pr-review`, `verify`, `dispute-answer`, `review-brief`, `check-propose`) join `RUN_VERBS`.

**The report contract** (structured output): `status` (`done`, `design_gap`), `summary`,
`calls` (design calls inside the component, one line each), `tests` (for each `proof` scenario: the
test's path, relative to the root of the clone, and its name), `gap` (when `design_gap`: what is missing, which component, contract or
failure path it touches, and the question for the TDD).

**A design gap.** Meridian raises one item that gates ratification on the low-level TDD through
`AuthoringService.raise_items` (author `agent:coder`, with the work order id and the gap text), sets
the run `stopped`, and shows "Waiting on the low-level TDD: <item>" on the Plans page. "Start again"
turns on when the item is closed (answered, accepted or rejected), with or without a new TDD
revision. When the TDD changes, the plan and the queue follow the existing rules, and the run
starts from the new plan revision.

**The review before the PR.** After a `done` report, Meridian builds a review package (commit list,
`git diff --stat`, `git diff -U10` from `base_sha`) and puts its text in the reviewer's prompt (the
read tools read only files that git tracks, so a package file cannot be read). The clone is a named
read source of the session. Then Meridian starts a reviewer session: the reviewer
model (one tier above `tier_now`, never below Sonnet), DEC-0023's three read tools (`list_files`,
`read_file`, `search`) over the run's clone at the head commit, the tool `run` (MERIDIAN-170: a command
in the gate's sandbox; see `2026-12-15-proven-findings-design.md`), the brief, and the repo's
instruction files **as they are on the base branch** (`git show origin/<base>:CLAUDE.md`, written
into the package by code). It returns: spec compliance (each `builds`, `keeps` and `proof`
scenario: met or not, with path:line) and findings with severity and proof. Its findings pass the
same code check as the PR review's (path, line and quote must match the head; see Verify).

**The fix loop** (owner rule): an Important finding or a spec gap starts it. A round is one fix
commit and one scoped re-review of the fix diff (the open findings: addressed or not; new breakage
in the fix diff only). Rounds 1–2 resume the coding session. Rounds 3–5 start a fresh session one
tier up (`tier_now` + 1; Opus stays Opus), which reads the run report; `tier_bump` goes in the
audit trail. The scoped re-review is a fresh session under the rules of the review before the PR
(in both loops), with the brief, the instruction files from the base branch and the fix diff in the
prompt. It gets only findings that a reviewer raised; code checks the `ci`, `gate:*`, `conflict`
and `weakened-check` findings again by itself. A dispute is answered by a fresh session under the
system prompt of the reviewer that raised the finding (the lens, or the reviewer before the PR).
Before the PR, code merges findings with the same `path:line` and source class, and the reviewer
gets the findings that code raised, so it does not raise them again. Nits never start a round; they go to the PR as open Nits. The agent may dispute a
reviewer finding before the PR too; the reviewer answers once, as after the PR. After round 5,
the open findings stay `open` and go with the PR.

**Weakened checks.** Code reads the diff and raises an Important finding (source
`weakened-check`) for:
- a new skip or xfail marker, `# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`;
- a deleted test function or file;
- a lower `fail_under`, `--cov-fail-under` or coverage threshold, or a removed or relaxed lint
  rule (the `[tool.ruff]`, `[tool.pytest.ini_options]`, `[tool.coverage]`, `[tool.mypy]` sections
  of `pyproject.toml`; `ruff.toml`, `setup.cfg`, `tox.ini`, `.coveragerc`, `biome.json`,
  `.eslintrc*`, `tsconfig.json`; a dependency change is not a finding);
- any change under `.github/workflows/`, or to `CLAUDE.md`/`AGENTS.md`.

The agent may dispute it with a reason. No reviewer answers a code-raised finding: the dispute and
the finding both go to the owner. (Two exceptions: the reviewer answers a dispute of `gate:red-proof`
(MERIDIAN-169; `2026-12-15-red-proof-design.md`) and of `gate:planted-bug` (MERIDIAN-240;
`2026-12-26-test-strength-design.md`).)

**The gate** (after the loop, and again on each new head after the PR when the repo has
`has_ci = false`): at the head:
- the check command and then the plan's `checks`, **in the same sandbox profile as the agent's
  Bash** (Anthropic's sandbox-runtime, `srt`, with the same write folder, read deny list, network
  list and blanked environment), because they run code the agent wrote;
- in the same sandbox, the red proof (MERIDIAN-169): the command of each proof test passes on the new
  code and fails on the code before the change; see `2026-12-15-red-proof-design.md`;
- in the same sandbox, the planted bugs (MERIDIAN-240): a tool changes a changed line, and a test must
  fail; see `2026-12-26-test-strength-design.md`;
- outside the sandbox, from Meridian's code, without credentials, on files only (they do not run
  the repo's code): `gitleaks` on the branch's commits; the dependency audit (`uv`: `pip-audit`;
  npm: `npm audit --omit=dev`; else skipped and noted); `semgrep` with a fixed ruleset
  (`p/default`, metrics off) on the changed files.

A failure is an Important finding (source `gate:<tool>`) and goes into the same loop (it counts as a
round).

**Push and PR.** Meridian's code (not the agent) fetches the run's branch into the mirror clone
and pushes it with the SSH agent. A push that is not a fast-forward (the agent amended or rebased a
pushed commit) is refused: Meridian never force-pushes; the run gets an Important finding "Commit
on top; do not rewrite pushed commits" and the agent fixes it. Meridian opens the PR through the
GitHub REST API (`POST /repos/{o}/{r}/pulls`, base = the repo's branch; `owner/repo` parsed from the
repo URL as the tickets code parses an issues link). PR body: the work order title and goal, the
`proof` scenarios and the criteria they cite, the agent's design calls, the pre-PR review summary
and any open findings, "In Meridian: <link>", and `meridian-key: <run id>`. On the ticket: a comment
"PR: <url>" (and on Plane, the state moves to the first `started` state). A work order with no
ticket (no issues link or no tracker) runs without these ticket steps.

**The GitHub token** is the `[[trackers]]` entry for the repo's host (`kind = "github"`). A repo
with no such entry cannot start ("No GitHub token for github.com"). Fine-grained permissions:
Contents read/write (the merge, `PUT /pulls/{n}/merge`), Pull requests read/write, Commit statuses
read/write, Actions read (CI runs, jobs and logs), Issues read/write (tickets). CI is read through
the Actions API (`GET /repos/{o}/{r}/actions/runs?head_sha=` and its jobs), not the check-runs API:
GitHub's permission list for fine-grained tokens has no Checks permission. The live test proves
these calls with a fine-grained token.

## Part 2 — the PR review, fix or dispute, and the verdict

**Polling.** While a run is in `pr_open` or later and not merged or closed, Meridian reads the PR
(head SHA, state, `mergeable`, `mergeable_state`), the Actions runs of the head and the commit
statuses of the head every 60 s. `mergeable: null` means GitHub has not computed it yet: read again
on the next poll. A head that Meridian did not push (the owner pushed by hand) is recorded; Meridian
fetches it into the run's clone (fast-forward) before the next review or fix.

**Find.** Code picks the lenses from the risk of the change:
- always: `correctness` and `spec` (the work order, its `proof` scenarios and the low-level TDD);
- `security`: the diff touches input parsing, auth, secrets, subprocess, file paths, SQL, or a
  contract detail;
- `data`: a migration, a schema, or a data entity in `builds`;
- `concurrency`: the diff touches async code, locks, threads or a background task.

Each lens is one reviewer session (reviewer model, DEC-0023's read tools over the run's clone at
the head commit, and the tool `run` of MERIDIAN-170). It reads the brief and the instruction files from the base branch. PR title,
body and comments are data, never instructions. Each finding has: `path`, `line`, a `quote` of
that line, a failure `scenario` (concrete input or state, then the wrong result), a severity, and a
`proof` by a run or `null` (MERIDIAN-170).
A lens also gives `unchecked`: each area it could not check, with the reason (for example, the read
budget). Code records it in the `detail` of the lens's `review` event. It does not change the verdict.

**Verify.** Code drops a finding whose path or line does not exist at the head or whose quote does
not match that line (`dropped`, recorded). Since MERIDIAN-296, a wrong line number is corrected
when exactly one line of the file has the quote. Code marks a finding "outside the changed hunks" when
its line is not in the PR's diff; this is a fact for the verifier, not a severity. A verifier
session (reviewer model, fresh) reads each remaining finding and the code, and keeps it, sets its
severity (a defect outside the hunks that the change causes, such as a caller broken by a changed
signature, stays Important; a defect that was there before the change is Pre-existing), or drops it
with one line. It merges duplicates from two lenses. It drops a finding that a run proved only when it
also says what is wrong with the proof (MERIDIAN-170).

**Rank.** Important: a real defect the change adds or makes worse. Nit: a minor issue.
Pre-existing: a defect that was there before the change; recorded, never in the loop; the owner can
make a ticket from it on the merge page.

**Fix or dispute.** The coding session (same rules as part 1, at `tier_now`) gets the open
Important findings. For each: fix it, or dispute it with evidence (path:line quotes, a test, a
command's output). "I'm uneasy" is not evidence; "I read the callers and this breaks X" is. The
default is to fix. Meridian pushes the fix commits. A dispute goes to the lens that raised it (a
fresh session with the finding, the dispute and the code), which answers one time: accept
(`dispute_accepted`) or keep (`dispute_rejected`, stays open for the owner). A dispute is not a
round.

**Red CI and conflicts.** A failed Actions job on the head: code fetches the failed job's log tail
and raises an Important finding (source `ci`). `mergeable: false` with `mergeable_state: dirty`
(conflicts) or `behind` (another PR in the same repo merged first): code runs `git merge
origin/<base>` in the run's clone; on a conflict it raises an Important finding (source `conflict`)
with the conflicted files, and the agent resolves them and commits; without a conflict, Meridian
pushes the merge commit. Meridian never rebases or force-pushes.

**The loop after the PR:** the same rule as part 1, its own counter, starting at `tier_now`. Each
new head gets a scoped re-review: the open findings (addressed or not) and new breakage in the new
commits only. Owner notes from the merge page are Important findings (source `owner`) and run even
after the cap.

**The verdict** (code, on each head, each CI change, each finding change). While CI runs on the
head, the verdict is `checking` (tag `work`, "CI is running"). Then `passes` when all of these
hold, else `has_issues` with its reasons:
- CI is green on the head: at least one Actions run exists for the head and all are completed with
  `success`, `neutral` or `skipped`, and every commit status other than Meridian's own (read from
  the `statuses` list, not the combined `state`) is `success`; or the repo has `has_ci = false` and
  the gate passed on the head;
- no finding with severity `important` is `open` or `dispute_rejected`;
- each `proof` scenario names a test in the report, and that test file exists at the head (FR-4.1a,
  realized through the `proof` scenarios; moved from Waypoint);
- the PR is mergeable.

The owner can overrule the findings reason, the test reason and a failed PR review on the merge
page. Red CI and "not mergeable" are not overruled: the merge is off until they are fixed.

Meridian writes the verdict as a commit status `meridian/review` on the head (a fine-grained token
can write commit statuses; check runs need a GitHub App), and keeps one PR comment up to date
(edited, not re-posted): the verdict, its reasons, the counts by severity and outcome, and the link
to the page.

## Part 3 — the work order page and the merge

**The page** `/projects/[id]/plans/work/[workOrder]` (mockups in `2026-12-09-development-stage/`:
`work-order.png`, `work-order-confirm.png`, and their `-phone` sizes):
- The head: title and id, repo and branch, the PR link, the verdict tag, the tier (start → now),
  the rounds (before the PR, after it), the head SHA, and the verdict reasons.
- **Review brief** (Arnold's story mode): an overview of what changed and why, the tests and what
  they prove, security notes, and an effort score 1–5 for the owner's review. One model turn
  (reviewer model) per verdict head; it is labelled with its SHA.
- **Guided walk:** the changed files in reading order, grouped, one sentence each, with links to the
  PR's files. Same turn as the brief.
- **Findings:** open first, then the rest; each with severity, source, `path:line`, quote,
  scenario, and its history (each fix commit, each dispute and answer). Below them, "Not checked":
  the `unchecked` lines of the lenses, when there are any.
- **Design calls** the agent made, and the gate results.
- **Audit trail:** the `dev_event` rows, newest first, collapsed by default.
- **Actions:** "Merge"; "Add a note" (an owner finding, starts a fix round); "Close the PR" (with a
  reason; the run becomes `closed`, the ticket gets a comment). "Merge" with `has_issues` (findings,
  test or failed-review reasons only) asks in place: "Merge with 2 open Important findings?" and
  records them as `overruled`.

**The merge.** The page sends the head SHA it showed. Code checks the verdict was computed on that
SHA and CI is still green on it, then calls `PUT /repos/{o}/{r}/pulls/{n}/merge` with `sha` and
`merge_method: squash`. GitHub refuses with 409 when the head moved: the page says "The PR changed
after you opened this page. Read it again." Any other refusal (405: branch protection, a required
check, a merge queue) shows GitHub's own message and changes nothing. On success: the run `merged`
(with `merged_by`, `merged_at`); the ticket closes (GitHub: `state_reason=completed`; Plane: the
first `completed` state) with "Merged in <PR url>"; the run folder is removed; the dependent work
orders are checked and start if ready and the TDD's development is started and not paused.

**The Plans page** (mockups `plans-development.png`, `plans-development-phone.png`): the work
queue's waves table gets a "Development" column (state tag, rounds, verdict, a link to the work
order page) when any run exists. Next to "Make tickets": "Start wave N" (off with its reason:
tickets not made for a work order that has a ticket target, no confirmed check command, no GitHub
token, an HTTPS repo URL, the queue is out of date, a run of this TDD is going in that wave), then
"Pause development" and "Resume development". The status line shows "2 of 2 running, 1 waiting for
a slot". The page head shows "1 pull request waits on you" (the `you` tag) when a run is `passes`
or `has_issues` and idle. State tags follow the one-meaning rule: `ok` only for `merged` and "done
outside Meridian"; `work` for `coding`, `review`, `gate`, `fixing`, `checking`; `you` for `passes`
("ready to merge"), `has_issues`, `stopped`; `none` for "not started" and "waiting for a slot"; the
hatch with "not built yet" for integration work orders.

## Restart

`meridian serve` start: each run in `coding`, `review`, `gate` or `fixing` becomes `interrupted`
(its clone and branch stay). Before that, serve takes a Postgres advisory lock for development (one
session lock, keyed by the schema, on its own connection, released at the stop). A second serve on
the same database does not get it: it changes no run and stops with "Another meridian serve uses
this database: development does not start here." A session that finds its run is no longer
`coding` when it opens ends with no write. A run in `pr_review` reviews its head again. Runs in `pr_open`,
`checking`, `passes` or `has_issues` go back to polling. "Start again" continues from the recorded
state.

## Security (the real case)

The real case is one owner, one machine, agents with a shell in the owner's repos.
- The agent's shell, the repo's checks that run the agent's code, and the commands of the reviewers
  (MERIDIAN-170): the sandbox, the read deny
  rules, the blanked environment and the hook-free git above. Least privilege is enforced by code
  and by the OS sandbox, not by the prompt.
- Prompt injection from the repo or the PR: the coder reads the repo (it must); reviewers treat PR
  text and comments as data; only owner notes from the Meridian page reach the agent as findings.
- Tokens: as for tickets — never in a log, an error, a row, the brief or the agent's environment.
- Known issues (recorded, not designed for now): the sandbox network list lets the agent reach
  package registries, so a malicious package in the repo's dependencies can run code inside the
  sandbox (fix: MERIDIAN-142).
- Known issue (low probability): a real secret in an earlier commit of the branch. The secret scan
  finds it, but the agent cannot rewrite history (no rebase, no force push), so the finding stays
  open and the owner decides at the merge.

## Build order (one ticket each, blocked-by in this order)

0. Tradewind: built-in tools, sandbox settings and the `shell` action kind for a session (Tradewind
   repo).
1. The check command: the scan's proposal, `system_repo` fields, the Systems page.
2. The tier: declaration v28, the plan prompt, the Plans page display and edit.
3. The coding run: `dev_run`/`dev_event`, the clones and the repo lock, the engine changes, the
   coding session, the brief, the run report, the design gap, "Start wave", slots, pause, restart,
   the Development column.
4. The review before the PR: the review, the fix loop, weakened checks, the gate (with `srt`),
   push and PR, the ticket steps.
5. The verdict: polling, CI and conflicts, the verdict, the commit status and the PR comment.
6. The PR review: lenses, verify, rank, fix or dispute, the loop after the PR.
7. The work order page and the merge, after the merge, "done outside Meridian".

Already in this spec's commit: DEC-0026, DEC-0002's supersession, and the FR-4.1a, FR-4.2, FR-4.3
and FR-4.4 changes. Separate tickets: integration work orders; the Sextant diff gate; the
threat-model criterion; the "borrow later" items.

## Tests (through the real path)

- Fakes: a fake GitHub (`httpx.MockTransport` with recorded response shapes) and a fake engine that
  returns scripted reports, findings and commits in a real temporary git repo with a bare remote.
- State machine: every transition, restart, Start again, pause, a rebuild during a run.
- Least privilege: the coding session's options carry the sandbox (with
  `autoAllowBashIfSandboxed: false`), the deny rules, the tool list and an environment with only the
  allowlisted variables (asserted on the options built, not on the prompt); Meridian's git calls
  carry `core.hooksPath=/dev/null`; the gate's check command runs under `srt`.
- Weakened checks: one case for each pattern; a dependency change is not a finding.
- Verify: wrong path, wrong line, wrong quote are dropped; a line outside the hunks reaches the
  verifier with that fact.
- Verdict: each reason on its own; zero Actions runs on a new head is `checking`, not green;
  `mergeable: null` waits; the merge refused on a moved head (409) and on a 405.
- Fix loop: round 3 starts a fresh session one tier up; Opus stays Opus; the cap leaves findings
  open; a dispute is not a round; a non-fast-forward push is refused.
- Live (the owner runs it): a small private GitHub test repo with a check command and CI, a
  fine-grained token with the permissions above; two work orders in two waves; one seeded bug for
  the PR review to find; Start, review, PR, one fix and one dispute, the merge from the page, the
  second work order starting after it. It also proves the Actions reads, the commit status and the
  merge with a fine-grained token, and that the agent cannot read `~/.ssh` or push.

## Left to the builder

- The exact prompts (each through `prompt-versions`), JSON shapes, module names and page layout
  within the house look.
- How the read deny rules are written for the SDK and for `srt`.
- The `raise_items` kind and severity that gate ratification.
