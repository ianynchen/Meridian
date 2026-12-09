# The development stage: code, review, pull request, merge

Status: draft for the builder check, 2026-12-09. Not approved. Parent ticket and child tickets:
made after approval (one per part below, linked by blocked-by). Research:
[coding-and-review.md](../../research/coding-and-review.md). Decision record: DEC-0026 (accepted: the
owner's ruling of 2026-12-09) supersedes DEC-0002, FR-4.4, and part of DEC-0018.

## Why

Meridian ends today at tickets: a ratified plan gives a work queue, and "Make tickets" puts each
work order in Plane or GitHub. The code is then written outside Meridian. DEC-0002 gave that work
to Waypoint. The owner's ruling (2026-12-09): "Forget about waypoint. Everything happens in
Meridian: coding, code review, PR review, all the way until merge."

The record stays in Meridian. A work order already says what to build (`builds`), what it must
not break (`keeps`), how to prove it (`proof`) and what it waits on (`depends_on`), and the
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
   maps each tier to a Claude model (proposed: Haiku, Sonnet, Opus). Code decides from the facts it
   can count; the planner judges how exact the spec is.
10. **Reviewers use another Claude model (B),** not another family. My rule, for the owner to
    correct: one tier above the coder, never below Sonnet; Opus-coded work gets a fresh Opus
    reviewer.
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
   own git worktree of its repo, on its tier's model, test first.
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
- GitLab and other code hosts (GitHub only, as for PRs today).
- Webhooks, a GitHub App, a VM (MERIDIAN-142). Meridian polls.
- The Sextant diff gate at PR time (DEC-0002's consequence). Own ticket.
- Repos in an ecosystem the scan cannot install (no `uv` and no Maven/Gradle): the repo's check
  command still runs, but the dependency audit is skipped and says so.
- Measures over the outcome records (later, with the seeded-bug set).

## Anti-goals

- The agent pushes, merges, approves, force-pushes, deletes a branch or touches the base branch.
- The agent reads Meridian's config, tokens, or the owner's SSH keys.
- A merge of a head the owner did not see on the page.
- A finding without proof reaches the owner.
- The agent lowers the repo's own checks and nobody sees it.
- A ticket or PR text becomes the record. Meridian stays the record (FR-4.2).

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
any active state → stopped (design gap) | failed (error, with one line) | interrupted (restart)
pr_open and later → closed (the owner closed the PR)
```

- **ready:** the work order has a wave, its repo has a confirmed check command, and every work
  order in its `depends_on` is `merged`. A wave-1 work order has no needs.
- A `stopped`, `failed` or `interrupted` run shows "Start again" on the Plans page. It continues on
  the same branch and worktree from the recorded state.
- **A slot** (of the `parallel` limit) is held while an agent session of the run is active
  (`coding`, `review`, `gate`, `fixing`). A run that waits on CI, on the owner or on the low-level
  TDD holds no slot.
- `passes` and `has_issues` are not final: a new head, a new CI result or an owner note computes
  them again.

## Data (migration `0037-development`)

- `dev_run`: `id`, `tdd_id`, `plan_id`, `work_order`, `repo_id`, `branch`
  (`meridian/<work-order-id lower case>`), `base_ref`, `base_sha`, `head_sha`, `state`,
  `tier_start`, `tier_now`, `rounds_pre`, `rounds_post`, `pr_number`, `pr_url`, `verdict`,
  `verdict_sha`, `stop_reason`, `error`, `started_at`, `ended_at`, `merged_by`, `merged_at`.
  Unique (`tdd_id`, `plan_id`, `work_order`) for a run that is not `merged` or `closed`.
- `dev_finding`: `id`, `run_id`, `stage` (`pre_pr`, `pr`), `source` (`reviewer:<lens>`, `gate:<tool>`,
  `ci`, `conflict`, `weakened-check`, `owner`), `severity` (`important`, `nit`, `pre_existing`),
  `path`, `line`, `quote`, `scenario`, `state` (`open`, `fixed`, `disputed`, `dispute_accepted`,
  `dispute_rejected`, `overruled`, `dropped`), `raised_sha`, `closed_sha`.
- `dev_event`: the audit trail, append-only: `run_id`, `at`, `actor` (`agent:<model>`,
  `meridian`, `human:<operator>`), `kind` (`started`, `commit`, `push`, `review`, `finding`, `fix`,
  `dispute`, `dispute_answer`, `gate`, `ci`, `verdict`, `pr_opened`, `note`, `merged`, `closed`,
  `stopped`, `tier_bump`), `sha`, `detail` (jsonb, no secret).
- `system_repo` gets `check_command` (text), `check_proposed` (text, from the scan), `has_ci`
  (bool), `check_confirmed_at`.
- `dev_queue`: one row per TDD while its development is started: `tdd_id`, `started_from_wave`,
  `paused` (bool).

## Settings (`meridian.toml`, edited on the settings page as other keys are)

```toml
[development]
parallel = 2                      # proposed; the owner confirms
work_dir = "~/meridian-work"      # clones and worktrees; refused inside a git repo
coder_profile = "coder"           # a Tradewind profile with models for small, standard, complex
allowed_domains = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "repo.maven.apache.org"]

[profiles.coder.models]           # proposed; the owner sets them
small = "claude-haiku-5-5"
standard = "claude-sonnet-5-5"
complex = "claude-opus-5-5"
```

The cap of 5 rounds and the bump after round 2 are constants (owner rule), not settings.

## Part 1 — the coding run and the review before the PR

**The check command.** The scan already clones each repo. After a scan, a short agent turn (no
tools; input: the README, the CI files under `.github/workflows/`, `CLAUDE.md`, `AGENTS.md`, the
`Makefile` and `pyproject.toml`/`package.json` scripts, read by code) proposes one command that
installs and runs the repo's checks (example: `uv sync --frozen && uv run pytest -q && uv run ruff
check .`) and whether the repo has CI. The Systems page shows the proposal; the owner edits it and
confirms. A repo with no confirmed check command makes its work orders wait ("Confirm the check
command of <repo>").

**The tier.** Declaration v28 adds to each work order `tier` (`small`, `standard`, `complex`,
`required: false`) and `tier_reason` (text). The plan agent fills both; its guidance: "small: one
module, one or two files, and the low-level TDD gives the exact names, signatures and test cases;
complex: see the rule below; else standard." Code then raises the tier to `complex` when the work
order `builds` a contract detail or a data entity, or modules of more than one component, or a
flow step on a failure path. A plan under v27 has no tier: code uses its rule, else `standard`.
The Plans page shows the tier and its reason, and the owner can change it before the run starts.

**The clone and the worktree.** Meridian keeps one full clone per repo in `work_dir/<repo-name>`
(made on the first run, `git fetch` before each run, through the SSH agent as the scan does). Each
run: `git worktree add -b <branch> work_dir/runs/<run-id> origin/<repo branch>`. The worktree stays
until the run is `merged` or `closed`.

**The brief.** Meridian writes the brief to `work_dir/runs/<run-id>.brief.md`, outside the worktree
(so it is never committed). It holds, from Meridian's record (FR-4.2: not from the ticket):
the work order (title, goal, `builds`, `follows`, `keeps`, `proof`, `no_proof`); each acceptance
criterion it cites, with its text from the ratified FRD and its `completes`/`advances` mark; the
parts of the low-level TDD that the work order's refs name; the rules of the run (test first; commit
only; the design-gap rule; the report contract). The repo's own instruction files
(`CLAUDE.md`, `AGENTS.md`) are read from the worktree as the agent finds them.

**The coding session** (Tradewind, Claude backend, a new session kind `code`):
- Model: the coder profile at `tier_now`.
- `cwd`: the worktree. Built-in tools on for this kind only: `Read`, `Edit`, `Write`, `Glob`,
  `Grep`, `Bash`. No web tools, no MCP servers, no project settings, hooks or plugins
  (`setting_sources=[]`, as DEC-0018).
- Bash runs in Claude Code's sandbox: `enabled: true`, `allowUnsandboxedCommands: false`, writes
  only under the worktree, network only to `allowed_domains`.
- Read deny rules for `~/.config`, `~/.ssh`, `~/.claude`, `~/.codex` and `work_dir` outside this
  run's worktree and brief.
- The environment has no credentials: no `SSH_AUTH_SOCK`, no `GITHUB_TOKEN`, `GH_TOKEN`,
  `ANTHROPIC_API_KEY`; `GIT_TERMINAL_PROMPT=0`. So `git push` and `gh` fail even if a rule misses
  them. Policy rules also deny `git push`, `git merge`, `git rebase`, `git reset --hard`,
  `git branch -d/-D`, `git checkout <base>`, `git config`, and `gh`, with the reason in the record.
- Tradewind change (its own ticket in the Tradewind repo, blocks part 1): a session option that
  turns on a named list of built-in tools and passes `SandboxSettings` and read deny rules to the
  Claude backend. Today the backend always sets `tools=[]`.
- Limits: the agent time cap and tool-call cap from `Limits`, with values for `code` that the owner
  sets (proposed: 60 min and 400 tool calls).

**The report contract** (structured output): `status` (`done`, `design_gap`), `summary`,
`calls` (design calls inside the component, one line each), `tests` (for each cited AC marked
`completes`: the test's path and name), `gap` (when `design_gap`: what is missing, which
component, contract or failure path it touches, and the question for the TDD).

**A design gap.** Meridian raises one item that gates ratification on the low-level TDD through
`AuthoringService.raise_items` (author `agent:coder`, with the work order id and the gap text), sets
the run `stopped`, and shows "Waiting on the low-level TDD: <item>" on the Plans page. After the
TDD is ratified again, the plan and the queue are rebuilt, and the owner presses "Start again".

**The review before the PR.** After a `done` report, Meridian builds a review package (commit list,
`git diff --stat`, `git diff -U10` from `base_sha`) and starts a reviewer session: the reviewer
model (one tier above, never below Sonnet), read-only tools (`Read`, `Glob`, `Grep`) on the
worktree, the brief, and the repo's instruction files **as they are on the base branch** (`git show
origin/<base>:CLAUDE.md`, written into the package by code). It returns: spec compliance (each
`builds`, `keeps` and cited AC: met or not, with path:line) and findings with severity and proof.

**The fix loop** (owner rule): an Important finding or a spec gap starts it. A round is one fix
commit and one scoped re-review of the fix diff (the open findings: addressed or not; new breakage
in the fix diff only). Rounds 1–2 resume the coding session. Rounds 3–5 start a fresh session one
tier up (`tier_now` + 1; Opus stays Opus), which reads the run's report file for what was tried;
`tier_bump` goes in the audit trail. Nits never start a round; they go to the PR as open Nits.
After round 5, the open findings stay `open` and go with the PR.

**Weakened checks.** Code reads the diff and raises an Important finding (source
`weakened-check`) for: a new skip or xfail marker, a new `# noqa`, `# type: ignore`,
`eslint-disable` or `@ts-ignore`; a deleted test or a test with fewer asserts; a lower coverage
or lint threshold; any change under `.github/workflows/`, to the check command's config files, or to
`CLAUDE.md`/`AGENTS.md`. The agent may dispute it with a reason; the owner sees both.

**The gate** (after the loop): in the worktree, at the head: the check command; `gitleaks` on the
branch's commits; the dependency audit for the ecosystem (`uv`: `pip-audit`; npm: `npm audit
--omit=dev`; else skipped and noted); `semgrep --config auto` on the changed files. A failure is an
Important finding (source `gate:<tool>`) and goes into the same loop (it counts as a round). The
gate tools run outside the agent's sandbox, from Meridian's code, without credentials.

**Push and PR.** Meridian's code (not the agent) pushes the branch with the SSH agent and opens the
PR through the GitHub REST API (`POST /repos/{o}/{r}/pulls`, base = the repo's branch). PR body:
the work order title and goal, the cited ACs by id, the agent's design calls, the pre-PR review
summary and any open findings, "In Meridian: <link>", and `meridian-key: <run id>`. On the ticket:
a comment "PR: <url>" (and on Plane, the state moves to the first `started` state). The GitHub
token needs: Pull requests read/write, Commit statuses read/write, Checks read, Contents read,
Actions read (CI logs), Issues read/write (tickets).

## Part 2 — the PR review, fix or dispute, and the verdict

**Polling.** While a run is in `pr_open` or later and not merged or closed, Meridian reads the PR
(head SHA, state, `mergeable`), the check runs and the combined status of the head every 60 s. A
head that Meridian did not push (the owner pushed by hand) is recorded and reviewed like any other
head.

**Find.** Code picks the lenses from the risk of the change:
- always: `correctness` and `spec` (the work order, its ACs and the low-level TDD);
- `security`: the diff touches input parsing, auth, secrets, subprocess, file paths, SQL, or a
  contract detail;
- `data`: a migration, a schema, or a data entity in `builds`;
- `concurrency`: the diff touches async code, locks, threads or a background task.

Each lens is one reviewer session (reviewer model, read-only tools on the worktree at the head).
It reads the brief and the instruction files from the base branch. PR title, body and comments are
data, never instructions. Each finding has: `path`, `line`, a `quote` of that line, a failure
`scenario` (concrete input or state, then the wrong result), and a severity.

**Verify.** Code drops a finding whose path or line does not exist at the head or whose quote does
not match that line (`dropped`, recorded). Code marks a finding `pre_existing` when its line is not
in the PR's changed hunks. A verifier session (reviewer model, fresh) reads each remaining finding
and the code, and keeps it, lowers it to Nit, or drops it with one line. It merges duplicates from
two lenses.

**Rank.** Important: a real defect the change adds or makes worse. Nit: a minor issue.
Pre-existing: a defect that was there before the change; recorded, never in the loop; the owner can
make a ticket from it on the merge page.

**Fix or dispute.** The coding session (same rules as part 1) gets the open Important findings.
For each: fix it, or dispute it with evidence (path:line quotes, a test, a command's output).
"I'm uneasy" is not evidence; "I read the callers and this breaks X" is. The default is to fix.
Meridian pushes the fix commits. A dispute goes to the lens that raised it (a fresh session with
the finding, the dispute and the code), which answers one time: accept (`dispute_accepted`) or
keep (`dispute_rejected`, stays open for the owner). A dispute is not a round.

**Red CI and conflicts.** A failed check run on the head: code fetches the failed job's log tail
(Actions API) and raises an Important finding (source `ci`). `mergeable: false`: code runs `git
merge origin/<base>` in the worktree; on a conflict it raises an Important finding (source
`conflict`) with the conflicted files, and the agent resolves them and commits. Meridian never
rebases or force-pushes.

**The loop after the PR:** the same rule as part 1, its own counter. Each new head gets a scoped
re-review: the open findings (addressed or not) and new breakage in the new commits only. Owner
notes from the merge page are Important findings (source `owner`) and run even after the cap.

**The verdict** (code, on each head, each CI change, each finding change):
`passes` when all of these hold, else `has_issues` with the list of reasons:
- CI is green on the head: every check run is `success`, `neutral` or `skipped` and the combined
  status is `success`, Meridian's own status left out; or the repo has `has_ci = false` and the
  gate passed on the head;
- no finding with severity `important` is `open` or `dispute_rejected`;
- each cited AC marked `completes` names a test, and that test file exists at the head (FR-4.1a,
  moved from Waypoint);
- the PR is mergeable.

Meridian writes the verdict as a commit status `meridian/review` on the head (a token can write
statuses; check runs need a GitHub App), and keeps one PR comment up to date (edited, not
re-posted): the verdict, its reasons, the counts by severity and outcome, and the link to the page.

## Part 3 — the work order page and the merge

**The page** `/projects/[id]/plans/work/[workOrder]` (mockups in `2026-12-09-development-stage/`: `work-order.png`, `work-order-confirm.png`, and their `-phone` sizes):
- The head: title and id, repo and branch, the PR link, the verdict tag, the tier (start → now),
  the rounds (before the PR, after it), the head SHA.
- **Review brief** (Arnold's story mode): an overview of what changed and why, the tests and what
  they prove, security notes, and an effort score 1–5 for the owner's review. One model turn
  (reviewer model) per verdict head; it is labelled with its SHA.
- **Guided walk:** the changed files in reading order, grouped, one sentence each, with links to the
  PR's files. Same turn as the brief.
- **Findings:** open first, then the rest; each with severity, source, `path:line`, quote,
  scenario, and its history (each fix commit, each dispute and answer).
- **Design calls** the agent made, and the gate results.
- **Audit trail:** the `dev_event` rows, newest first, collapsed by default.
- **Actions:** "Merge"; "Add a note" (an owner finding, starts a fix round); "Close the PR" (with a
  reason; the run becomes `closed`, the ticket gets a comment). "Merge" with `has_issues` asks in
  place: "Merge with 2 open Important findings?" and records them as `overruled`.

**The merge.** The page sends the head SHA it showed. Code checks the verdict was computed on that
SHA and CI is still green on it, then calls `PUT /repos/{o}/{r}/pulls/{n}/merge` with `sha` (GitHub
refuses when the head moved) and `merge_method: squash`. A refusal shows "The PR changed after you
opened this page. Read it again." On success: the run `merged` (with `merged_by`, `merged_at`); the
ticket closes (GitHub: `state_reason=completed`; Plane: the first `completed` state) with "Merged in
<PR url>"; the worktree is removed; the dependent work orders are checked and start if ready and
the TDD's development is started and not paused.

**The Plans page** (mockups `plans-development.png`, `plans-development-phone.png`): the work queue's waves table gets a
"Development" column (state tag, rounds, verdict, a link to the work order page) when any run
exists. Next to "Make tickets": "Start wave N" (off with its reason: tickets not made, no confirmed
check command, a run of this TDD is going in that wave), then "Pause development" and "Resume
development". The status line shows "2 of 2 running, 1 waiting for a slot". The page head shows
"1 pull request waits on you" (the `you` tag) when a run is `passes` or `has_issues` and idle.
State tags follow the one-meaning rule: `ok` only for `merged`; `work` for `coding`, `review`,
`gate`, `fixing`; `you` for `passes` ("ready to merge"), `has_issues`, `stopped`; `none` for "not
started" and "waiting for a slot"; the hatch with "not built yet" for integration work orders.

## Restart

`meridian serve` start: each run in `coding`, `review`, `gate` or `fixing` becomes `interrupted`
(its worktree and branch stay). Runs in `pr_open` or later go back to polling. "Start again"
continues from the recorded state.

## Security (the real case)

The real case is one owner, one machine, agents with a shell in the owner's repos.
- The agent's shell: the sandbox, the read deny rules and the credential-free environment above.
  Least privilege is enforced by code and by the OS sandbox, not by the prompt.
- Prompt injection from the repo or the PR: the coder reads the repo (it must); reviewers treat PR
  text and comments as data; only owner notes from the Meridian page reach the agent as findings.
- Tokens: as for tickets — never in a log, an error, a row, the brief or the agent's environment.
- Known issues (recorded, not designed for now): a merge done on GitHub is not seen by Meridian, so
  dependent work orders stay waiting (fix if needed: poll the PR state); the sandbox network list
  lets the agent reach package registries, so a malicious package in the repo's own dependencies
  can run code inside the sandbox (fix: MERIDIAN-142).

## Build order (one ticket each, blocked-by in this order)

0. Tradewind: built-in tools and sandbox settings for a session (Tradewind repo).
1. Part 1a: check command (scan proposal, Systems page), tier (v28, Plans page), `dev_run`,
   `dev_event`, settings, clone and worktree, the coding session, the design gap, the brief.
2. Part 1b: the review before the PR, the fix loop, weakened checks, the gate, push and PR.
3. Part 2: polling, find-verify-rank, fix or dispute, CI and conflicts, the verdict, the status and
   comment.
4. Part 3: the work order page, the merge, after the merge, Start wave and Pause, restart.
5. DEC-0026, DEC-0002's supersession and the FR-4.1a, FR-4.3 and FR-4.4 changes land with this spec.

Separate tickets: integration work orders; the Sextant diff gate; the threat-model criterion; the
"borrow later" items.

## Tests (through the real path)

- Fakes: a fake GitHub (`httpx.MockTransport` with recorded response shapes) and a fake engine that
  returns scripted reports, findings and commits in a real temporary git repo with a bare remote.
- State machine: every transition, restart, Start again, pause.
- Least privilege: the coding session's options carry the sandbox, the deny rules, the tool list
  and an environment with no credential (asserted on the options built, not on the prompt).
- Weakened checks: one case for each pattern.
- Verify: wrong path, wrong line, wrong quote are dropped; a line outside the hunks is
  pre-existing.
- Verdict: each reason on its own; the merge refused on a moved head.
- Fix loop: round 3 starts a fresh session one tier up; Opus stays Opus; the cap leaves findings
  open; a dispute is not a round.
- Live (the owner runs it): a small private GitHub test repo with a check command and CI; two work
  orders in two waves; one seeded bug for the PR review to find; Start, review, PR, one fix and one
  dispute, the merge from the page, the second work order starting after it.

## Left to the builder

- The exact prompts (each through `prompt-versions`), JSON shapes, module names and page layout
  within the house look.
- How the read deny rules are written for the SDK.
- The `raise_items` kind and severity that gate ratification.
