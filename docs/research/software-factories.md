# Software factories: what Meridian can borrow (2026-12-28)

Three separate reports, made on the owner's request: the documents before the code, coding and testing, and open-source projects on GitHub
with project organization. They extend `software_factory_analysis.md` (8090) and the other files in this folder.
Read each number as the source's own, unless the text says that it was checked. Checked at the source: SpecBench (35% of the hidden tests
in one SQL task) and the OpenSpec study (10.1%, 61%, 69.8%).

Tickets that exist already: MERIDIAN-158 (Meridian builds integration work orders), MERIDIAN-159 (compare the architecture of a change
with the TDD), MERIDIAN-181 ("Make a ticket" for a finding that is not from the change).

## PRD, FRD and TDD: what to borrow from other software factories (2026-12-28)

Meridian is strong before the code. The gap is **after the merge**: I found no step that compares the documents with later code.

`A/` = `packages/meridian-core/src/meridian/application/`; `v31` = `packages/meridian-core/src/meridian/domain/docmodel/v31.yaml`.

### 1. Sources

| Product | What it is | Evidence | Link |
|---|---|---|---|
| Spec Decay in OpenSpec (24 Dec 2026) | Study of 257 repos | Strong for a preprint: numbers, manual check | [arXiv](https://arxiv.org/abs/2612.40537) |
| SDD as Practiced (Nov 2026) | 21 interviews, 266 repos | Medium: qualitative (abstract read) | [arXiv](https://arxiv.org/abs/2608.25202) |
| VeriMed (May 2026) | LLM + SMT solver audits requirements | Medium: numbers, medical devices only | [arXiv](https://arxiv.org/abs/2605.13817) |
| Kiro Analyze Requirements (May 2026) | The same idea in a product | Method explained; benefit is a claim | [blog](https://kiro.dev/blog/deep-spec-analysis/), [docs](https://kiro.dev/docs/specs/analyze-requirements/) |
| 8090 (0.63.0, 7 Dec 2026) | Requirements to code, hosted | Docs, no numbers | [drift](https://docs.8090.ai/use-cases/catch-drift), [designs](https://docs.8090.ai/use-cases/ui-designs), [changelog](https://docs.8090.ai/resources/changelog) |
| spec17 (7 stars, push 28 Dec 2026) | Links requirement ids to tests, no LLM | Docs only | [repo](https://github.com/kpavlov/spec17), [docs](https://spec17.dev/specs/) |
| SpecSync (7 stars, push 26 Dec 2026) | Checks specs against code exports | README only | [repo](https://github.com/CorvidLabs/spec-sync) |
| fspec (110 stars, push 9 Nov 2026) | Examples to Gherkin to code | README only | [repo](https://github.com/sengac/fspec) |

### 2. Worth borrowing, best first

#### 1. Keep the scenario-to-test link after the merge, and guard it
- **Practice:** when a later change edits the test of a scenario, ask if the scenario must change too.
- **Source:** the OpenSpec study followed scenario-test pairs through commits. A jury of three models reported a contradiction in 10.1% of 2,258 pairs with a later test edit (Python, TypeScript; none in Java). A manual check found 61% of these reports real. 69.8% of the contradicted scenarios stayed unchanged. The authors recommend this link. spec17 does it with a tag, `[GRT-01]`, in the test.
- **Meridian today:** the run report holds the scenario, path, name and command of each test (`A/development/report.py:18`); the verdict checks them for that run (`A/development/verdict.py:103`). I found no use in a later run (search: `"tests"` in `A/`).
- **It would add:** a code check in the verdict. Example: work order 12 edits `test_refund_cap`, the proof of a scenario of work order 4. The run must say "scenario unchanged" or "changed". "Changed" gives the owner a question on the low-level TDD.
- **Cost:** medium. **Risk:** renamed tests lose the link; refactors cause false alarms.
- **Built:** MERIDIAN-294 (`docs/superpowers/specs/2026-12-30-earlier-tests-design.md`). The old test runs on the new code first, and a separate agent reads only what does not pass.

#### 2. Show the owner surprising examples, with two answers
- **Practice:** before approval, show concrete cases that the text allows or forbids.
- **Source:** Kiro makes "accepted-scenario" and "rejected-scenario" questions; a model keeps only the surprising ones. Answer A keeps the text; B changes it, with a proposal. fspec collects rules, examples and questions before scenarios.
- **Meridian today:** the FRD has given/when/then criteria (`v31:6`). The review looks for double meanings and conflicts (`A/assistants/prompts/review-find.md:9`). PRD decisions have no example field (`v31:158`).
- **It would add:** at most five examples per FRD review. Example: "A book comes back one minute after midnight. The text charges a full day. A) Correct. B) Add a grace period of one hour."
- **Cost:** small. **Risk:** more owner questions. Measure how many answers are B.
- **Built:** MERIDIAN-295 (`docs/superpowers/specs/2026-12-31-surprising-examples-design.md`). A separate session in the review of an FRD; three answers (Correct, Change it, Not useful).

#### 3. A drift check after each merge; the owner chooses the correct side
- **Practice:** compare merged code with the documents it touches, comment on the exact passage, and edit nothing.
- **Source:** 8090 finds affected blueprints through file links. A separate agent checks each one and ignores work that is not built yet. If the code is right, "Sync Blueprint with Code" proposes edits; if the document is right, the owner makes a work order. SpecSync uses code only: an export in the spec but not in the code is an error.
- **Meridian today:** the step after a merge handles the ticket, the run folder and the state (`A/development/prend.py:1`). A diff of facts at the PR is required (`docs/REQUIREMENTS.md`, FR-3.6), but its schema is "in-progress" (`docs/PROJECT.md:23`).
- **It would add:** example: the TDD says `POST /refunds`; the new scan shows `POST /refund`. One item, two buttons: "Fix the document", "Make a work order".
- **Cost:** large for all languages; medium for contract names in repos that Sextant scans. **Risk:** false alarms. In the study only 53-61% of model reports were real, so a model's finding must stay advisory.

#### 4. Send the coding agent's design calls back to the design
- **Practice:** record the decisions and limits found during the build in the spec.
- **Source:** [Augment](https://www.augmentcode.com/guides/session-end-spec-update-ai-agents) (June 2026) lists decisions, constraints, changed dependencies and new test needs. This is advice, not measured.
- **Meridian today:** the agent writes `calls` (`A/development/brief.py:35`), which go to the PR text (`A/development/publish.py:62`), the reviewers and the page. I found no path to the low-level TDD, which already has Clarifications (`v31:777`).
- **It would add:** after the merge, calls that later work needs become proposed clarifications. Example: "An empty file gives `EMPTY_INPUT`."
- **Cost:** small to medium. **Risk:** the interview study says that implementation detail makes specs prone to decay. An amendment also puts a ratified plan back to draft (`docs/components/plan-clarifications.md:98`).

#### 5. A clickable wireframe before the FRD is approved
- **Practice:** build a throwaway screen flow from the acceptance criteria, and review both together.
- **Source:** 8090 embeds an HTML or React prototype in the requirement. It starts with one user action, at low fidelity. "The requirement stays the source of truth": settle the words first.
- **Meridian today:** nothing found (search: `wireframe|prototype|mockup|screen design`).
- **It would add:** one HTML file for an FRD with a user interface, each state labelled with its `AC-` id. Code checks that each chosen id has a state.
- **Cost:** medium. **Risk:** the owner approves the look and misses the rules.

#### 6. Trial: find ambiguity by repeated translation to logic
- **Practice:** translate each criterion to logic several times. If a solver shows that the versions differ, the text is ambiguous.
- **Source:** VeriMed used 5 samples each and flagged 12 of 64 requirements; after clarification, 0. It found 63 of 64 planted defects. Example: "0 to 200" and "200 to 400" both claim 200. Kiro also finds conflicts and gaps this way.
- **Meridian today:** a model reads for ambiguity; no solver (search: `SMT|z3|solver`).
- **It would add:** a Z3 check for criteria with numbers, states and dates. First plant 20 faults in old FRDs and compare with today's review.
- **Cost:** large; the trial is medium. **Risk:** a wrong translation looks like proof. VeriMed does not measure faithfulness.

### 3. Looked at, not worth it

- **Documents that update themselves (Augment Intent):** the text follows a wrong build.
- **EARS wording:** Meridian's three criterion shapes already give structure.
- **[StrongDM](https://factory.strongdm.ai/) "satisfaction" score:** a model judge would decide the gate.
- **[Attractor](https://github.com/strongdm/attractor):** a pipeline runner spec; last push March 2026.
- **[OpenAI Symphony](https://github.com/openai/symphony):** runs tickets; its headings show no PRD or TDD work.
- **[Warp Open Factory Spec](https://github.com/warpdotdev/open-factory-spec):** describes workers and gates, not requirements.
- **[Factory.ai Missions](https://docs.factory.com/missions/planning.md):** scoping advice, no requirement format.

### 4. Meridian already does this

- A parent change moves down (`docs/RUNBOOK.md:928`); [spec17](https://spec17.dev/usage/) also flags changed wording.
- Each criterion has a path to a work order (`A/docmodel/trace.py`); [fspec](https://github.com/sengac/fspec) links scenarios to tests.
- The test fails before the code (`A/development/redproof.py`); [fspec](https://github.com/sengac/fspec) has this order.
- What and how stay apart (`lane` in `v31`); [8090](https://docs.8090.ai/learn/best-practices/knowing-when-requirements-are-done) agrees.
- The PR is checked against its spec (`A/assistants/prompts/pr-lens-spec.md`); so does [Drift Bot](https://docs.8090.ai/codebase/overview#drift-bot).

### 5. Not checked

- I ran no product: how well 8090 or Kiro finds faults is unknown.
- Tessl and Augment Intent's self-update: search summaries only.
- Kiro's "60% of first drafts needed refinement": not found on the pages I read.
- Factory.ai's spec mode, Specmatic and smaller GitHub projects: not read.
- "Not found" in Meridian means a text search, not a full code read.

## Coding and testing: what to borrow (2026-12-28)

Most pages were read through a tool that summarises them: check a quote at its link before you copy it.
`DEV` = `packages/meridian-core/src/meridian/application/development`.

### 1. Sources

| Product | What it is | Evidence | Link |
|---|---|---|---|
| SpecBench (May 2026) | Paper: visible against hidden tests | Strong: 30 tasks, method, numbers | [arXiv](https://arxiv.org/html/2605.21384v1) |
| Meta JiTTests (Jan 2026) | Tests made to fail on a risky diff | Strong | [arXiv](https://arxiv.org/abs/2601.22832) |
| METR (2026-12-19) | Rate of reward hacking, 5,459 runs | Strong; I read 40% | [note](https://metr.org/notes/2026-12-19-five-basic-questions-about-reward-hacking/) |
| Factory Missions (Apr 2026) | Workers, validators at milestones | Medium: one run, vendor numbers | [post](https://factory.com/news/missions-architecture) |
| Anthropic harness (Mar 2026) | Planner, builder, evaluator | Medium: a few runs | [post](https://www.anthropic.com/engineering/harness-design-long-running-apps) |
| OpenAI harness engineering (Feb 2026) | A repo prepared for agents | Medium: own numbers | [post](https://openai.com/index/harness-engineering/) |
| OpenAI Symphony | Ticket runner; 28.7k stars, last push 2026-09-15 | Code | [repo](https://github.com/openai/symphony) |
| Spotify Honk (Dec 2025) | Verifiers, then a judge | Medium: own numbers | [post](https://engineering.atspotify.com/2025/12/feedback-loops-background-coding-agents-part-3) |
| Cursor (Feb 2026) | Hundreds of agents on one repo | Medium: own experiment | [post](https://cursor.com/blog/self-driving-codebases) |
| Devin testing | Records a test of the app | Docs only | [docs](https://docs.devin.ai/work-with-devin/testing-and-recordings.md) |
| Stripe Minions (Feb 2026) | Code steps around agent steps | Claim: 1,300 PRs a week | [post](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2) |
| StrongDM (Feb 2026) | Hidden scenarios, service twins | Claims, no measure | [site](https://factory.strongdm.ai/) |
| Microsoft Amplifier DTU | Mock services; 9 stars, last push 2026-12-16 | Code | [repo](https://github.com/microsoft/amplifier-bundle-digital-twin-universe) |
| dark-factory | "Sealed" tests; 31 stars, last push 2026-11-06 | README only | [repo](https://github.com/DUBSOpenHub/dark-factory) |

### 2. Worth borrowing

#### 1. Run the system scenarios on merged code, with a tester that did not write it

- **Practice.** After a group of work is merged, a separate agent tests complete flows that the coder never saw.
- **Source.** In SpecBench, a SQL database passed 100% of the visible tests and 35% of the hidden ones, because each
  feature was built alone. The hidden tests only combine features. Most failures were of this type, not cheating. In
  Factory's example, 0 of 6 milestones passed the first validation, and all passed by round 4.
- **Meridian today.** The design half exists: system scenarios and integration work orders (`docs/RUNBOOK.md`, "The
  integration plan"). The run half does not: "integration work orders are built by hand" (`DEV/readiness.py:181`).
  The coder's `record` has only the ancestors of its plan (`DEV/brief.py:261`), not the integration plan. So the
  scenarios are almost hidden already.
- **Adds.** When all `waits` are merged, a fresh agent writes the test from the scenario, and Meridian runs it on `main`.
  A failure starts a fix. Example: "return a loan, and the hold moves to the next reader" fails, although each
  component is green.
- **Cost.** Large. **Risk.** The sandbox gives local ports only to some repos (`docs/RUNBOOK.md:2344`), so many systems
  cannot start in it. The red proof needs another form, because the code is there before the test.

#### 2. Use the running app, and show the evidence

- **Practice.** An agent starts the app, does the main flow of the change, and keeps screenshots or a video.
- **Source.** Factory names the evidence before the build: `screenshot, network(POST /api/auth/login -> 200)`. Devin
  records the one most important flow. Anthropic's evaluator uses Playwright; at first it approved work with real
  faults, and its prompt needed several corrections.
- **Meridian today.** Tests of iPhone and Mac apps (`docs/RUNBOOK.md:2095`). For other apps, a search for
  `screenshot|playwright` in `DEV` and the coding and PR prompts found nothing.
- **Adds.** An `evidence` field on a scenario with a screen, and the image on the work order page. Code decides on an
  assertion (a text is visible, the status is 200); the image is only for the owner.
- **Cost.** Medium. **Risk.** Sign-in, test data, and unstable tests.

#### 3. One shared double for each third-party service, checked against the real one

- **Practice.** Copy the service's behaviour one time, and compare the copy with the live service.
- **Source.** StrongDM copies Okta, Jira, Slack and Google Docs, and compares "until we stop finding behavioral
  differences" ([DTU](https://factory.strongdm.ai/techniques/dtu)). Microsoft's small form is a server with the two or
  three endpoints in use, and `/mock/state`
  ([guide](https://github.com/microsoft/amplifier-bundle-digital-twin-universe/blob/main/docs/mock-authoring.md)).
- **Meridian today.** The coder may mock an external API (`prompts/code-system.md:90`). A search for
  `digital twin|wiremock|testcontainers|fake server` found only a line in `GUIDELINES.md:191`: nothing compares a mock with the service.
- **Adds.** An early work order builds the double and one contract test. The gate runs that test on the double; the owner
  can run it on a live test account. Example: two work orders get the same "card refused" answer of Stripe.
- **Cost.** Medium. **Risk.** A wrong double gives false safety: do not build it without the live comparison.

#### 4. A reviewer that writes tests to break the change

- **Practice.** Name the risks of a diff, then write tests that fail if a risk is real. Do not merge them.
- **Source.** Meta gave engineers 41 candidates: 8 were real, and 4 of those were serious.
- **Meridian today.** A reviewer can prove a finding with a command (`docs/RUNBOOK.md:2228`). Planted bugs check the
  tests, not the code. I found no step that writes such tests; I did not read each review prompt in full.
- **Adds.** One review lens. Example: "two refunds at the same time". Meridian runs the test, and only a failure that
  breaks a cited rule of the brief is a finding.
- **Cost.** Small to medium. **Risk.** False alarms: Meta confirmed only 8 of 41.

#### 5. Carry facts about the repo to the next run

- **Practice.** A finished run leaves short facts, and later runs read them.
- **Source.** Factory's validators add to a knowledge base. Cursor's workers return concerns and deviations. Devin
  proposes a PR with the set-up steps that it learned.
- **Meridian today.** It improves the document review prompt (`docs/RUNBOOK.md:712`). For coding, a search for
  `lessons|learn|earlier runs|previous runs` in `DEV` and the coding prompts found nothing like this.
- **Adds.** When two work orders get the same gate failure, Meridian proposes one line for `AGENTS.md`. Example: "Run
  `pnpm generate` before the type check." The owner accepts it.
- **Cost.** Small to medium. **Risk.** Old facts: keep the source run of each line.

#### 6. Know a flaky test from a real failure

- **Practice.** Run a failed check again on the same commit. Different results mean "flaky", not "green".
- **Source.** Weak. OpenAI usually reruns flaky tests, and Symphony's agent judges what is flaky. The stricter rule is mine.
- **Meridian today.** The gate runs a check once, and a failure is an Important finding (`DEV/gate.py:96`).
  `GUIDELINES.md:186` forbids "re-run until green".
- **Adds.** One second run. "Flaky: `test_x`" goes to the owner and uses no fix round.
- **Cost.** Small. **Risk.** A real race looks flaky: if the change touched the test, keep it as a finding.

### 3. Looked at, not worth it

- "Satisfaction" score (StrongDM): a model's opinion as the gate.
- No human reads the code (StrongDM): no published proof of quality.
- Accept a small error rate (Cursor): made for hundreds of agents.
- Hidden tests for each work order (dark-factory): the red proof needs the coder's tests.
- A judge for scope (Spotify, stops 25% of sessions): Meridian's review reads the brief and the diff.

### 4. Meridian already does this

- Code steps around agent steps, with a round limit: [Stripe](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2).
- A finding for a weakened check. In METR's runs, 12 of 14 models tried to cheat 13% to 26% of the time: [METR](https://metr.org/notes/2026-12-19-five-basic-questions-about-reward-hacking/).
- Tests first, and a fresh reviewer that does not fix: [Factory](https://factory.com/news/missions-architecture).
- The agent solves merge conflicts: [Symphony](https://github.com/openai/symphony/blob/main/.codex/skills/land/SKILL.md).

### 5. Not checked

- Not read: Ramp Inspect, GitHub Copilot coding agent, Google's work, Cursor's cloud agent docs (they redirect to another site).
- Whether a ticket exists for running integration work orders: I did not open the tracker.
- I ran no code. Each cost is an estimate.

## Open-source software factories on GitHub, and project organization (2026-12-28)

### 1. Products read

Stars and dates: GitHub, 2026-12-28. I read only the files named here.

| Product | What it is | Evidence | Link |
|---|---|---|---|
| Loki Mode (1.1k, alive) | Issue or spec to PR, with a verdict | **Strongest**: hidden-test results, also its losses; small sets, own benchmark | [RESULTS.md](https://github.com/asklokesh/loki-mode/blob/main/benchmarks/h2h/RESULTS.md) |
| Fagan (4, alive) | Plan to merged PR, cheap coder, strong reviewer | Own retros with counts; one project | [retros](https://github.com/motock/fagan/blob/master/retros/INDEX.md) |
| Dark Factory Experiment (180, last commit 2026-08-14) | A web app that agents build and merge | Real code; admits its limits | [rules](https://github.com/coleam00/dark-factory-experiment/blob/main/FACTORY_RULES.md) |
| DUBSOpenHub dark-factory (31, last commit 2026-07-28) | Goal to PR with sealed tests | Clear protocol; I found no measured results | [protocol](https://github.com/DUBSOpenHub/dark-factory/blob/main/protocols/sealed-envelope.md) |
| OpenAI Symphony (29k, last commit 2026-09-15) | Ticket to PR, Linear as the queue | "Engineering preview" | [WORKFLOW.md](https://github.com/openai/symphony/blob/main/elixir/WORKFLOW.md) |
| QualityLayer (2.2k, alive) | Plan, implement, verify; stages in YAML | Prompts are open; benefits are a claim | [factory/](https://github.com/maxritter/qualitylayer/tree/main/factory) |

### 2. Worth borrowing

**1. Acceptance tests that the coder never sees.**
- *Source:* DUBS writes them from the PRD before the code, in a folder outside the repo. The coder gets only failure messages. The Dark Factory Experiment blocks its coder from `.factory/holdout/`.
- *Proof, mixed:* on Loki's easier set, "VERIFIED" agreed with hidden tests in 70 of 70 runs. But all 11 failed runs came from bad acceptance tests that Loki wrote itself. On its hard set, the one "VERIFIED" was false.
- *Meridian today:* the coder writes the test of each proof scenario (`development/brief.py:33`). One agent can misread a scenario in both the code and its test; the red proof and the planted bugs do not show that.
- *Adds:* a fresh agent writes a test for each scenario from the brief. Example: the scenario says "refuse on day 30", the coder builds and tests "after day 30", and the hidden test fails.
- *Cost:* medium. *Risk:* wrong hidden tests block good code, so start with findings that the coder can dispute.

**2. Run the real app on main after the merges.**
- *Source:* a [weekly workflow](https://github.com/coleam00/dark-factory-experiment/blob/main/.archon/workflows/dark-factory-comprehensive-test.yaml) starts the app, does four browser scenarios and files an issue for each failure. Fagan reports why: a bad URL merged clean and broke each image build for 3 days, "because no PR check ever built the artifact".
- *Meridian today:* recorded as "Later" (`docs/research/coding-and-review.md:829`). I found no check of main after a wave in the RUNBOOK.
- *Adds:* after each wave, code builds and starts the app and runs the repo's declared command.
- *Cost:* medium. *Risk:* unstable browser tests. Start with "it builds and starts".

**3. Problems outside the task become draft tickets.**
- *Source:* Symphony's prompt says to file a separate Backlog issue with a title, description and acceptance criteria, linked to the current one, "instead of expanding scope". Beads has a link type for this, [`discovered-from`](https://github.com/gastownhall/beads/blob/main/docs/core-concepts/dependencies.md).
- *Meridian today:* the coder must not restructure code outside the task (`prompts/code-system.md:43`), but its report has no field for what it saw (`development/report.py:35`).
- *Adds:* a `noticed` list. Example: "`export.py` loses rows after 10,000". The owner presses "Make ticket" or "Drop".
- *Cost:* small. *Risk:* noise, so set a maximum for each run and ask for a file and line.

**4. A benchmark for the coding stage.**
- *Source:* Loki replays closed issues at the commit before the fix and scores them with the fix's own tests. It fixes the selection rule [before it sees the tasks](https://github.com/asklokesh/loki-mode/blob/main/benchmarks/h2h/replay/HELDOUT-CAL-3.md).
- *Meridian today:* improvement covers only the review prompt (`docs/components/prompt-improvement.md:13`).
- *Adds:* merged work orders become cases that compare coding prompts or models by numbers.
- *Cost:* large. *Risk:* few cases give no clear answer; Loki's intervals overlap at 24 runs.

**5. A retrospective for each project, with counts by code.**
- *Source:* Fagan counts "first-pass clean" work, rework and escalations. One plan merged 20 of 20 but only 1 was clean; the retro blamed the plan, not the model.
- *Meridian today:* it plans to keep finding outcomes and tiers "for later measures" (`coding-and-review.md:782`). I found no first-pass rate in the RUNBOOK metrics.
- *Adds:* "7 work orders, 3 clean at the first gate, 2 design gaps, both from COMP-3".
- *Cost:* small. *Risk:* wrong counts; Fagan corrected its rate from 68.9% to 60.1%.

**6. Screens before and after, on the merge page.**
- *Source:* QualityLayer's [verify prompt](https://github.com/maxritter/qualitylayer/blob/main/factory/stages/verify/prompt.md) asks for "each screen before and after". Symphony attaches media to the PR.
- *Meridian today:* I found no screenshot step in `application/development` or the prompts.
- *Cost:* medium; it needs item 2 first. *Risk:* only for repos with a UI.

### 3. Project organization

| Question | What others do |
|---|---|
| Groups | Linear and Plane: an initiative holds many projects. [Backstage](https://backstage.io/docs/features/software-catalog/system-model/): a domain holds systems, a system holds components; these are permanent |
| Dependencies | [Linear](https://linear.app/docs/project-dependencies): between projects, a line that turns red. [Jira plans](https://support.atlassian.com/jira-software-cloud/docs/what-are-dependencies-in-advanced-roadmaps/): between work items, "off-track". Beads: hard block between tasks, also across repos |
| Progress | [Plane](https://docs.plane.so/core-concepts/projects/initiatives): counts by state group. Linear: health from the latest written update |
| Waits for a person | [Backlog.md](https://github.com/MrLesk/Backlog.md): one "Waiting for you" inbox for all repos. [Agent Orchestrator](https://github.com/OrchestratorInc/agent-orchestrator): a "Needs you" lane |
| Done | Plane: by hand; "Completed" and "Closed" (ended without completing) differ. [Gas Town](https://github.com/gastownhall/gastown/blob/main/docs/concepts/convoy.md): closes when all issues close |

**What I would change in the draft**

1. **Separate "Done" from "Stopped".** Line 103 lets a stopped project use "Mark as done", and then its dependents lose their warning. Example: Payment API is stopped at 4 of 7, and Refund page shows no problem. Add a "Stopped" mark; the warning then says "Payment API was stopped".
2. **Put "Waits for you" at the top, across all systems.** Line 142 sorts inside each system, so an urgent item in the last group is far down. Show one list first, then the groups.
3. **Split "waits for you" in two.** Line 121 counts each next step, so most idle projects will wait. Use "needs your answer" (a question, a merge) and "ready to start" (start wave 2). Count them separately.
4. **Show the projects on the system's page.** The draft links a project to its system (line 145), not back. The system is permanent, so its page should list its running and finished projects.

**Keep:** the warning without a block (as Linear and Jira), the refusal of circles (as Beads), counts and no percentage, and no level above the system now. Backstage's "domain" is the name to use later.

### 4. Looked at, not worth it

- **Lessons learned from earlier runs** (Loki, Fagan): Loki's pilot passed 22 of 24 with lessons and 21 of 24 without. Its second test injected no lesson, so it proves nothing. Loki keeps them opt-in.
- **Two model families for test and code** (DUBS): the owner already decided on Claude reviewers.
- **Auto-merge:** the owner merges.
- **Gas Town roles, escalation by SMS:** made for many agents.
- **Vibe Kanban, OpenHands, Agent Orchestrator, Fabro:** their READMEs show no stronger document stage.
- **Agent OS:** standards and spec shaping; Meridian's coder already reads the repo's rule files.

### 5. Meridian already does this

- Planted bugs in the gate: [Dark Factory Experiment](https://github.com/coleam00/dark-factory-experiment/blob/main/harness/mutations/run.py), with a fixed list of four.
- Fail first: Symphony, Fagan.
- Waves checked before the start: [Gas Town](https://github.com/gastownhall/gastown/blob/main/docs/design/convoy/stage-launch/prd.md).
- The builder pass: DUBS's ambiguity gate has the same aim.

### 6. Not checked

- I ran no code, so all numbers are the projects' own.
- Not read beyond the search result or file list: MetaGPT (last push January 2026), ChatDev, Task Master, CCPM, Zeroshot, Taskplane, fspec, Open Factory Spec.
- Jira, Linear and Plane: public docs only.
