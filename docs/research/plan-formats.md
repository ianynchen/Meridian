# Research: how other systems build a plan

**Status: research, for the owner (2026-11-30).** The owner asked how the usual
plan-driven coding-agent systems build a plan, before Meridian builds its own plan
stage (a plan for each low-level TDD, then work orders from each plan). This file
records what the sources say and one proposal. §6 records what the owner decided.

**How to read the claims.** **Fact** means a source says it; the repository or the
local path follows in §7. **Inference** means this research concludes it. Quotes from
the web came through a tool that makes a summary of a page, so a quote may not be
exact; the Compound Engineering files were read raw. Where a source did not say a
thing, this file says "not found".

## 1. The sources

| Source | What it is | Read from |
|---|---|---|
| superpowers | Skills `writing-plans`, `executing-plans`, `subagent-driven-development` | Local files, version 7.0.2 |
| Matt Pocock's skills | `grilling`, `to-spec`, `to-tickets`, `implement-spec`, `tdd` | Local files, version 1.3.1 |
| Agent skills | `planning-and-task-breakdown`, `spec-driven-development`, `incremental-implementation` | Local files |
| GSD (Get Shit Done) | Planner, plan-checker, executor and verifier agents | GitHub (the archived repository) |
| gstack | Plan reviews by personas (`plan-ceo-review`, `plan-eng-review`), `review`, `qa`, `ship` | GitHub |
| Compound Engineering | `ce-plan`, `ce-work`, `ce-code-review`, `ce-doc-review`, `ce-compound` | GitHub, raw files |
| Spec Kit | `specify`, `clarify`, `plan`, `tasks`, `analyze`, `implement` and their templates | GitHub |
| OpenSpec, Kiro, Task Master | Read briefly | README or one page each |
| Waypoint | The owner's paused workflow control plane | The local repository |

## 2. What a plan is in each system (facts)

| System | The plan | One unit of work |
|---|---|---|
| superpowers | One file, `docs/superpowers/plans/YYYY-MM-DD-<feature>.md`: goal, architecture, global constraints copied from the spec, review focus, then tasks | A task with exact file paths, the interfaces it consumes and produces, and steps: write the failing test, run it (expected: fail), implement, run it (expected: pass), commit |
| Matt Pocock | A spec on the issue tracker, then tickets | A ticket: what to build (end-to-end behaviour), "blocked by", acceptance criteria. No file paths and no code, "because they go stale" |
| Agent skills | `tasks/plan.md` and `tasks/todo.md` | A task: description, acceptance criteria, verification, dependencies, files likely touched, a size (small, medium, large) |
| GSD | `.planning/phases/XX-name/{phase}-{plan}-PLAN.md` with front matter: `wave`, `depends_on`, `files_modified`, `requirements` (must not be empty), `must_haves` | An XML task: `<name>`, `<files>`, `<action>`, `<verify>`, `<done>` |
| gstack | A design document and a plan review report | No task format: not found |
| Compound Engineering | One "unified plan" file in `docs/plans/`: goal, product contract, planning contract, implementation units, verification contract, definition of done | A unit `U1`: goal, requirements, dependencies, files, approach, test scenarios, verification. No check boxes |
| Spec Kit | `specs/<feature>/`: `spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/`, `tasks.md` | A line: `- [ ] T012 [P] [US1] Create the model in src/models/x.py` (`[P]`: can run in parallel; `[US1]`: its user story) |
| Task Master | `tasks.json` | id, title, description, status, dependencies, priority, details, testStrategy, subtasks |
| Waypoint | A `plan` artifact, checked by a JSON schema | A task: id, description, `covers` (the ids of spec criteria), `test_cases`. No dependencies |

## 3. Where the systems agree (facts, then one inference)

1. **A plan comes from an approved spec, and each requirement is traced to a unit by id.**
   GSD refuses a plan with no requirement ids. Spec Kit's `analyze` reports a requirement
   with no task. Waypoint's `check-coverage` sends the plan back when a criterion has no
   task.
2. **One unit fits one fresh agent context, and is one commit or one pull request.** GSD
   is the strictest: "Each plan: 2-3 tasks maximum" and "Plans should complete within ~50%
   context". Compound: one unit is "one meaningful change that an implementer could
   typically land as an atomic commit". Matt Pocock: a ticket is "sized to fit in a single
   fresh context window". superpowers: split "only where a reviewer could meaningfully
   reject one task while approving its neighbor".
3. **Each unit carries its own proof.** A failing test first (superpowers, Spec Kit, Matt
   Pocock), `<verify>` and `<done>` (GSD), test scenarios with input, action and expected
   outcome (Compound), acceptance criteria (the agent skills, Matt Pocock).
4. **Dependencies are written down, and units with no shared files can run at the same
   time.** GSD: "Same-wave plans must have zero `files_modified` overlap". Spec Kit: `[P]`
   means "different files, no dependencies". Matt Pocock: "blocking edges", and work "the
   frontier".
5. **Open questions are closed before the plan is written.** Spec Kit's `clarify` asks at
   most 5 questions, and `plan` stops on an open clarification. GSD's `discuss-phase`
   writes the locked decisions before the planner runs. superpowers has a hard gate: no
   plan before the person approves the design.
6. **The plan is checked before any code, by an agent and then by a person.** GSD's
   plan-checker has about 12 checks (requirement coverage, task completeness, dependency
   correctness, scope, and "scope reduction", which always blocks), in a loop of at most 3
   rounds. Spec Kit's `analyze` has 6 passes over spec, plan and tasks. Compound's
   `ce-doc-review` runs a coherence reviewer and a feasibility reviewer each time.
7. **A fresh agent runs each unit and gets only that unit.** superpowers: "Never make a
   subagent read the whole plan file". GSD: "Pass paths only — executors read files
   themselves".
8. **Git is the record of progress.** Compound plans have "no `status` field": "execution
   progress is derived from git". superpowers keeps a ledger of commits and trusts "the
   ledger and `git log`" after a context reset.

**Inference.** These eight points are the same idea from three sides: a unit must be
small enough to do in one context, it must say how to know that it is done, and it must
say what it builds from the spec. The differences are in what the plan repeats from the
spec.

## 4. Where they disagree (facts)

| Question | Positions |
|---|---|
| Code and file paths in the plan | superpowers: exact paths and the test code, but "A plan longer than the code it describes has written the code instead". Matt Pocock: no paths and no code. Compound: files and an approach, and it warns against "2-5 minute micro-steps" |
| Progress marks in the plan | Spec Kit and the agent skills: check boxes. Compound: none |
| Learning after the work | Only Compound: `ce-compound` writes one learning into `docs/solutions/`, and the next plan reads it |
| A check after all the work | Only GSD: its verifier checks that the phase "achieved its GOAL, not just completed tasks" |
| Who runs the work | superpowers, GSD, Matt Pocock: a fresh agent for each unit. Agent skills, gstack: the same session |

gstack's own README says that its plan reviews "have not shown a measured gain yet" and
recommends them "for the thinking they force".

## 5. Waypoint (facts from the local repository, then a judgment)

- Waypoint is "A workflow control plane for AI coding agents". The host agent (Claude
  Code or Codex) does the work and calls Waypoint's command line; Waypoint decides
  whether the work can move forward. It does not start or supervise an agent, and it
  uses no agent SDK.
- A gate is a small pure Python module that reads recorded state. No model decides a
  gate. This agrees with Meridian's rule that code decides a gate.
- `docs/PROJECT.md` lists 13 delivered components. The last commit is from 2026-09-04;
  work stopped about three months ago. Some verification checks are still open.
- It has no code for a git branch, a commit or a pull request, and no intake of a ticket.
- Its `feature` workflow has intake, spec, a design review panel, a plan and a coverage
  check. This repeats Meridian's document pipeline (the owner: "a command line Meridian").

| Part | Judgment for Meridian's next stages |
|---|---|
| Its plan format | An idea only: a flat list with no dependencies |
| Its gates | The rules are good; the code would need a gate for each work order |
| Supervision of a coding agent to a pull request | Not useful as code: it starts no agent and has no git code |
| Its record of execution | Good ideas (visits, results, append-only artifacts), in its own store |
| Its workflow definition format | Well specified and tested; heavy for a linear document chain |

Two ideas are worth taking: a coverage check in code (each criterion has a task), and a
`checks.json` that each repository declares, which fails loudly when it is absent.

DEC-0002 gives the supervision of execution to Waypoint. Waypoint cannot do that today.
The decision needs a new look when Meridian reaches the execution stage. It does not
block the plan stage.

## 6. What this means for Meridian (a proposal, and the owner's decisions)

**Inference.** The other systems put design content into the plan because their spec is
thin. A Meridian low-level TDD already has the units with their interfaces, the
contracts, the data model, the flows, and the integration scenarios with exact expected
results (the Meridian web one has 56 scenarios). So a Meridian plan can be thin: it
cuts the work, orders it and traces it. It cites the design by id and does not describe
it again.

**Proposal.**

- A plan is a new document type. Its parent is one ratified low-level TDD.
- A work order is an item of the plan, with an id such as `WO-PRI1-03` *(proposal)*.

| Field of a work order | Content |
|---|---|
| Goal | What exists after this work order, in one or two sentences |
| Builds | The ids of the units, contracts and delta items of the low-level TDD that it builds |
| Proof | The ids of the scenarios that must pass after it |
| Depends on | The ids of the work orders that must be done first |
| Area | The modules that it touches. No code and no line numbers |
| Checks | The commands that must pass in the repository |

- The cut rule: one work order is one pull request and one fresh agent context, and it
  can be verified alone, so at least one scenario passes after it.
- Checks by code: each scenario and each unit of the low-level TDD is in at least one
  work order; each work order has a proof, or says "none" with a reason; each id that it
  cites exists; the dependencies have no cycle.
- A check by a model: can a coding agent build this work order from the work order and
  the blocks that it cites, with no question? The builder pass of a low-level TDD
  already asks this kind of question.
- Not in a plan: code, copied design text, and small steps.

**Owner decisions (2026-11-30).**

1. A work order is an item of the plan, not its own document. A ticket is made from each
   item.
2. One work order is one pull request.
3. A plan holds modules, and no code.

The build order is also decided: one thin slice from one ratified low-level TDD to a
merged pull request (plan, work orders, one system in the configuration, one ticket
adapter, execution), then wider. The plan stage is first.

Not decided: the first component (proposed: the Converter adapter), what runs the
coding agent, and a learning step after the work.

## 8. The planner and plan-check prompts, rule by rule (2026-12-01)

Sections 2 to 4 compare what a plan is. This section compares the rules that each system
gives its planner and the checks that it runs on a plan, with Meridian's plan prompt
(`prompts/plan.md`) and checks (`docs/components/plan.md` §5). Read: GSD
(`gsd-planner.md`, `gsd-plan-checker.md`, `plan-phase.md`), superpowers 7.0.2
(`writing-plans`), gstack (`plan-eng-review`, `plan-ceo-review`), Compound Engineering
(`ce-plan`, `ce-doc-review` and its reviewers), Spec Kit (`tasks.md`, `analyze.md`).

**Owner ruling (2026-12-01).** These are industry practice. Meridian can deviate, but not
without a good reason. When a plan of a trial is bad, look first at what these systems do
and Meridian does not: the table "Not taken yet" below.

**Second owner ruling (2026-12-01).** "We don't defer without a very good reason and require
user consent." So the table "Not taken yet" is a list of proposals. A row is a deviation
only when its last column says that the owner agreed.

**Equal or stronger in Meridian**

| Their rule | Meridian |
|---|---|
| Each requirement has a unit (GSD dimension 1, Spec Kit pass E, Compound origin re-read): a model checks it | Code checks it: each flow, contract detail, delta item and scenario is in a work order |
| A unit with no requirement (Spec Kit "unmapped tasks", Compound whole-doc reviewer) | `builds` is required and can name only ids of the design |
| No cycle and no forward reference (GSD dimension 3) | Code: `work-order-cycle`, `work-order-proof-unbuilt` |
| Each unit has an automated, specific proof (GSD `<verify>`, Compound test scenarios) | `proof` names scenarios with exact expected results; `no_proof` says what shows that it is done |
| A vertical slice, not a layer; the first unit goes end to end (GSD MVP mode, Spec Kit story phases) | The cut rule with a good and a bad example; step 2 of the prompt |
| After each unit a user can do something new (GSD MVP mode) | After each work order a scenario passes that did not pass before |
| Missing fact: flag it, do not invent it (GSD, Compound, gstack) | A finding on the low-level TDD; code refuses an item on the plan (`plan-asks`) |
| "Could another instance execute without a question?" (GSD), the feasibility reviewer (Compound) | The executor pass: a session tries each work order (plan.md §5.3) |
| The repository is safe after each merge (Compound PR groups) | `checks` of the Plan Summary must pass after each work order |

**Taken into the prompt and the criteria on 2026-12-01**

| Their rule | Source | In Meridian |
|---|---|---|
| No scope reduction: "v1", "simplified", "for now", "wired later" are forbidden, and the checker always blocks | GSD planner and dimension 7b; Compound "never trims what it did [ask]"; gstack "Never cut an established contract" | Prompt rule 6; review criterion `full`, blocking |
| Size in the two directions: split where a reviewer could reject one part and approve its neighbour; combine when neither is meaningful alone | superpowers "Task Right-Sizing"; GSD "combine signals" | Prompt rule 2; criterion `slice` |
| One maker for each shared thing | Compound PR groups | An item in two work orders: each goal says its part (prompt rule 6, criterion `full`) |
| A goal is an outcome, not a task | GSD goal-backward step 1 | Prompt rule 4, with a bad example |
| The checker reads the fields, not the names | GSD "DO NOT trust task names alone" | The text of criterion `slice` |

**Not taken yet: each row needs the owner's consent**

| Their rule | Source | The proposed reason (not agreed until the owner says so) |
|---|---|---|
| Exact file paths in each unit, and the test code | superpowers, GSD, Spec Kit | **The owner agreed (2026-11-30):** a plan holds modules and no code; the low-level TDD has the detail by id. Look here first when the executor pass or a coding agent asks "which file" |
| A size number (2 to 3 tasks, half a context window; 8 files or 2 new classes stops the review) | GSD, gstack, Compound scope guardian | **The owner agreed to deviate (2026-12-01).** A low-level TDD is often one microservice and can have many more than 3 items; the owner had no trouble with 10 or more items in one unit. A hard number would have no answer for a work order that really is larger. The two size tests of the prompt stay. Look here first when a coding agent cannot finish a work order in one session |
| Waves and parallel marks; "same wave, no shared file" | GSD, Spec Kit `[P]` | **The owner agreed to do it after the first trial (2026-12-01):** a work queue of the project. A button before development starts makes one ordered list of the work orders of all plans from the dependencies that code computes; it marks the work orders that can run at the same time (no dependency and no shared module); the owner can reorder within the dependencies |
| A word scan for scope reduction by code | GSD checker scans a word list | Meridian's code checks do not read wording (FR-1.3a); the criterion `full` does it with a model. Look here when a reduced work order passes the review |
| A list of deferred work in the plan ("NOT in scope") | gstack, Compound, GSD exclusions | A plan cannot defer: the design is the scope. To defer a thing, the owner changes the low-level TDD |
| A cap of 3 check rounds, then the person decides; the checker's issues go back to the planner | GSD revision loop; superpowers fix loop | **Taken (owner, 2026-12-01):** the review-fix loop of a plan (`docs/components/plan.md` §5.5): a fix run on the blocking findings, applied with no Accept, then a review again; at most 3 fix rounds, and a stop when the count of findings does not go down |
| A second model as outside voice; reviews by personas | gstack, Compound cross-model pass | **Taken (owner, 2026-12-01), by configuration:** the `review` verb gets a profile with a different model from the writing verb (RUNBOOK, "A review by a different model"). The owner chooses the models of each trial. Reviews by personas: not taken, no decision asked yet |
| Project rules (`CLAUDE.md`) checked against the plan | GSD dimension 10 | **The owner agreed (2026-12-01):** Meridian will not run next to a local Claude, so it reads no `CLAUDE.md`. Today the plan run takes the check commands from the documents and from the rule files of the configured repositories. The rules and the check commands become fields of a system when the Systems list is built |
| The five failure modes that the spec implies and no test exercises ("Review Focus") | superpowers | **Taken (owner, 2026-12-01), one level up:** the low-level design prompt writes an Error Handling item, a flow ending and then a scenario for at most five such cases that are probable and do harm, and the low-level review has the criterion `unmet` (v17), with an end condition. A plan only cites scenarios, so the rule is where the scenarios are written |
| A unit id never changes or is used again | Compound | **Taken (owner, 2026-12-01):** MERIDIAN-116, an id that a revision ever had is never given to a second item |

Not read in full: gstack's reality rows (their text is in a binary), parts of the Compound
reference files, GSD's successor repository (`open-gsd/gsd-core`), which adds checks of
the verify commands.

## 7. Sources

Local paths are under `~/.claude/plugins/cache/claude-plugins-official/` and
`~/.claude/skills/`.

- superpowers 7.0.2: `skills/writing-plans`, `skills/executing-plans`,
  `skills/subagent-driven-development`.
- Matt Pocock's skills 1.3.1: `grilling`, `to-spec`, `to-tickets`, `implement-spec`,
  `implement`, `tdd`.
- Agent skills: `planning-and-task-breakdown`, `spec-driven-development`,
  `incremental-implementation`.
- GSD: `github.com/gsd-build/get-shit-done` (archived; it points to
  `open-gsd/gsd-core`): `agents/gsd-planner.md`, `agents/gsd-plan-checker.md`,
  `agents/gsd-executor.md`, `get-shit-done/templates/phase-prompt.md`,
  `get-shit-done/templates/state.md`, `get-shit-done/workflows/plan-phase.md`,
  `execute-phase.md`, `discuss-phase.md`.
- gstack: `github.com/garrytan/gstack`: `plan-eng-review/SKILL.md`,
  `plan-ceo-review/SKILL.md`, `office-hours/SKILL.md`, `ship/SKILL.md`,
  `review/SKILL.md`, `ARCHITECTURE.md`.
- Compound Engineering: `github.com/EveryInc/compound-engineering-plugin`:
  `skills/ce-plan/SKILL.md` and its `references/`, `skills/ce-work/SKILL.md` and its
  `references/`, `skills/ce-compound/SKILL.md`, `skills/ce-doc-review/SKILL.md`.
- Spec Kit: `github.com/github/spec-kit`: `templates/tasks-template.md`,
  `plan-template.md`, `spec-template.md`, and `templates/commands/tasks.md`, `plan.md`,
  `clarify.md`, `analyze.md`, `implement.md`.
- OpenSpec: `github.com/Fission-AI/OpenSpec` (README). Kiro:
  `kiro.dev/docs/specs/feature-specs/`. Task Master:
  `github.com/eyaltoledano/claude-task-master` (`docs/task-structure.md`).
- Waypoint: the local repository (`README.md`, `docs/REQUIREMENTS.md`,
  `docs/PROJECT.md`, `library/definitions/schemas/plan.json`).

**Not verified.** The task formats of BMAD (the template was not found) and of Kiro
(its page does not show it). gstack's `plan-eng-review` sections file, its state files
and its resume. Third-party criticism of any system: one search result on GSD only, not
read at its source.
