# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/); versioning: [SemVer](https://semver.org/).

## [Unreleased]

### Added
- A real defect that an agent sees outside its task now reaches you (MERIDIAN-296, MERIDIAN-181). Example: the task adds a
  discount, and the function next to it rounds the tax before the sum. The work order page has the list "Problems outside this
  task", with the reports of the coding and test agents, the Pre-existing findings of the reviewers and the results of the
  gate that were also at the base. For each one you press "Make ticket" or "Drop"; a decided problem does not come back. No
  agent corrects these problems, and the pull request does not show them. Agent text in a pull request or a ticket notifies
  nobody and holds no hidden HTML. "Start again" no longer tells the agent to fix pre-existing findings. New metric
  `meridian.outside_problems`, with a panel on the dashboard. Migration 0062. RUNBOOK, "Problems outside the task". Core
  0.44.0, API 0.23.0, web 0.31.0.
- Before you approve an FRD, its review shows at most five surprising examples (MERIDIAN-295). Example: the FRD says "a fee for
  each calendar day that a book is late", and the example asks if a book that is one minute late must cost a full day. Answer each
  one with "Correct" (it becomes an acceptance criterion), "Change it" (the agent suggests the edit) or "Not useful". The switch
  "Examples" on the Settings page (`[agents] examples_pass`, on by default) turns it off. New metric `meridian.examples`, with a
  panel on the dashboard. The API gives the field `example` on an item and `examples_failed` on a document; the page shows "The
  examples were not made" when the session failed. Migration 0061. RUNBOOK, "Surprising examples". Core 0.43.0, API 0.22.0, CLI 0.19.0, web 0.30.0.
- A run that changes the test of an earlier scenario cannot change its rule without you (MERIDIAN-294). Example: the TDD says "A refund
  above $500 is refused", and a later work order changes the test to $1000. Meridian runs the old test on the new code. When it does not
  pass, a separate agent compares the new test with the approved text. Another rule stops the run with a question on the document; after the pull request it is a finding
  that waits for you. A renamed function or a moved test asks nothing. The coding agent gives a reason for each earlier test that it changes. New metric
  `meridian.earlier_tests`, with a panel on the dashboard. RUNBOOK, "The tests of earlier scenarios". Core 0.42.0, web 0.29.0.
- After each wave, also the last one, Meridian starts the app of each changed repo on `main` (MERIDIAN-293). A repo gets an optional
  "Start command" next to its check command; the scan proposes it, and only the owner confirms it. When the app does not start, the
  next wave does not start: the Plans page shows the output, with the last lines of each container, and has "Check again" and "Continue
  without the check". The Projects page shows "Repair main: shop does not start". A check is
  red, and its command does not run, when another program uses its port. A repo with no start command works as before. Most apps
  need the switch "Docker and local services in runs". Migration 0060. RUNBOOK, "The start check after each wave". Core 0.41.0, API 0.21.0,
  web 0.28.0.
- Agents build an integration work order also in a system with more than one repo, when the components of its scenarios are in one repo
  (MERIDIAN-299). Else it stays "built by hand", and the page names the repos: "its components are in more than one repo (mobile, shop)".
  The integration plan run gets the repo of each component. It puts the tests of one repo and the tests of more repos in different work
  orders, and code checks this. RUNBOOK, "Integration runs". Core 0.40.0, CLI 0.18.1.
- Agents build an integration work order when its system has one repo (MERIDIAN-158). "Start wave N" starts it as each other work order. A
  test agent, which did not write the code, writes a system test for each scenario, and gives a small change of the code that the test must find.
  Meridian runs the tests and tries these changes. When a test is red, a second agent corrects the code in the same pull request; it cannot
  change the test files of the first one. Before the pull request, a dispute about a test stops the run with a question on the TDD. The work order page shows which agent works and
  if each test found its small change. Migration 0059. RUNBOOK, "Integration
  runs". Core 0.39.0, API 0.20.0, web 0.27.0.
- A switch "Docker and local services in runs" on the Settings page (`local_services` in `[development]`, off by default, macOS
  only; MERIDIAN-158). With it, the commands of each run can use Docker and each program that listens on this machine. With Docker,
  an agent can read, change and delete each file of the account: turn it on only for repos that you trust. It goes on only when no
  run works. Meridian removes the containers, networks, volumes and built images of a run's Compose project. A run that needs a service says which
  one and what to do. RUNBOOK, "Docker and local services in runs". Tradewind v0.25.0. Core 0.38.0, API 0.19.0, CLI 0.18.0, web 0.26.0.

### Changed
- An integration work order that is built by hand does not hold the later waves (MERIDIAN-299). Before, each later wave waited until its
  ticket was closed. Core 0.40.0.
- The "Start wave" question counts the right work orders (MERIDIAN-299): with the integration work orders that an agent builds, and
  without a work order whose pull request was closed. Web 0.27.1.
- A resumed fix session of a run gets the current `allowed_domains`, the current list of files that it cannot read, and the current
  permissions (MERIDIAN-158), also with the switch for Docker off. Before, it kept those of its first start. Core 0.38.0.
- The landing page counts what waits on you as the Projects page does (MERIDIAN-276): with the pull requests that are ready to merge,
  and without the projects that are done or stopped. Web 0.25.0.
- The PRD draft does not name services, modules or components: the TDD decides them (MERIDIAN-277). Core 0.37.0.
- Each log line of `meridian serve` has its run id and its trace id, and all lines go to stderr;
  uvicorn's lines for each request were on stdout. `MERIDIAN_LOG_FORMAT=json` writes one JSON object
  for each line (MERIDIAN-247). CLI 0.10.0.
- The document page no longer has Promote or Decline for a decision; it lists the decisions
  and links to Decisions, "Waits on you".

### Fixed
- The Projects page says why a project stands still when each wave is complete and a work order is in no wave (MERIDIAN-297), for example an
  integration work order that waits for a work order that its plan has no more. Before, it named no next step. Core 0.37.1.
- An integration work order that waits for a component that the TDD has no more says so (MERIDIAN-297). Before, the Plans page said that the plan is
  not ratified. Core 0.37.1.
- A ticket that Meridian saw as done stays done after a restart (MERIDIAN-276): `ticket_link.done_at`, migration 0058. Before, the state was
  only in memory. Core 0.37.0.
- A command in the sandbox leaves no temporary files on the computer (MERIDIAN-290). Before, all commands shared `/tmp/claude`, which nobody
  empties: each gate of a C# repo left 32 MB there. You can delete the old files in `/tmp/claude` when no run works. Core 0.36.1.
- A hostile command can no longer lead the delete of its temporary folder to a file outside the sandbox (MERIDIAN-290). The steps that plant bugs
  had this defect. Core 0.36.1.
- The gate sees a silenced test, a deleted test and the changed code in a file with a letter that is not ASCII in its
  name, for example `test_größe.py` (MERIDIAN-279). Before, it did not find the file. Core 0.36.0.
- When a tool that plants bugs ends or reaches its time limit, Meridian also ends the processes that the tool left behind,
  in each language (MERIDIAN-279). Before, a test that never ends could continue to run and use one processor core. Core 0.36.0.
- A run no longer reads the passwords in the macOS keychain, or Meridian's own secret files, wherever they are: the
  configuration file, each `token_file` and each `api_key_file` (MERIDIAN-283). Before, only known places in the home folder were
  refused, so a command could read `/etc/meridian/meridian.toml` or a password with the program `security`. Core 0.34.0, CLI 0.15.1.
- `git replace` in the clone of a run no longer changes what Meridian and the secret scan see in a commit (MERIDIAN-274).
- The gate sees a silenced or deleted test, and a change to the rules of the checks, in Go, Rust, Java
  and Kotlin repos too (MERIDIAN-273). Before, a new `t.Skip()`, `#[ignore]` or `@Disabled` gave no
  finding. Core 0.26.1.
- A Java test or build can make a temporary file in a run on macOS, and a Kotlin repo builds (MERIDIAN-271).
  Before, the sandbox refused Java's temporary folder.
- A run can build and test a Go or a Rust repo that has dependencies (MERIDIAN-271). Before, the sandbox refused the
  registries and the caches in the home folder. A Python run can download packages again: with uv 0.14 on
  macOS, each download in the sandbox failed on the certificate. A list of your own in `allowed_domains`
  needs the four new hosts. Core 0.25.1.
- A TDD whose PRD and FRD have no NFR gets its details (MERIDIAN-265). Before, the run failed after
  three attempts, because it needed an entry in NFR Conformance and an entry names an NFR.
- A review no longer fails when it raises an item on a section that is newer than the last revision of
  the document, for example Decisions in an old PRD (MERIDIAN-257). The item is on the whole document.
- The end time of a review run is after the items that it stored (MERIDIAN-256). Before, it was the
  start of the transaction that stores them, so each item was later than its review. Old rows stay.
- The Grafana dashboard selects the data sources of a Grafana Cloud stack by itself, hides the column
  with the trace id in the lists, and shows the number in "Runs: count for each end state"
  (MERIDIAN-252). Import the file again to get this.
- Tradewind v0.22.1 (MERIDIAN-255). The duration of a database query has the buckets of the standard,
  0.001 to 10 s. Before, each query was in the bucket 0 to 5 s, so its 95% time showed as 4.75 s. The
  counts were right. Times from before the update stay wrong. Core 0.23.2.
- The read tools of a run list the names of its sources in their input schema (MERIDIAN-254). Before,
  an agent could give `name@commit`, the text of the prompt, as the name, and the call was refused.
  Core 0.23.1.
- Tradewind v0.20.0 (MERIDIAN-249, MERIDIAN-246). The tokens and the cost of a turn are those of the
  turn. Before, Codex gave the total of its thread for each turn, so a run on Codex with more than
  one turn saved too many tokens and could stop at its token cap too early. Tokens already saved are
  not corrected.
- A review finding on a conflict with a promoted decision stays `blocking` and holds Ratify
  (MERIDIAN-222). The quote rule set it advisory, because the words of a decision are not in the
  document or its parents. The rating pass rates no conflict that quotes a decision of the prompt.
- The prompts of a plan, an integration plan and a low-level TDD show the findings that the
  document raised on its parents and that the owner rejected, deferred or overruled, with the
  owner's reason, so that a run does not raise them again (MERIDIAN-222).
- A module that an agent proposed and no person has confirmed (MERIDIAN-236) shows on a waiting
  decision as `<name> (waits for confirmation in Systems)`, with a disabled checkbox and a link to
  Systems, Modules in the promotion form. Promotion refuses it: "Confirm <name> in Systems
  first." Core 0.13.1; API 0.7.1: `ScopeEntryOut.confirmed`; Web 0.13.1.

### Removed
- Breaking change, API 0.13.0: a request with no `readers` is a 422 in `POST /decisions/{id}/promotion`,
  `/scope` and `/revision`.
- Breaking change, API 0.7.0: the route `POST /decisions/{id}/promote` (use
  `POST /decisions/{id}/promotion`).
- Core 0.19.0: `DecisionSweep.context` (use `RunDecisions`; `DecisionSweep.provisional` gives the
  provisional list).
- Core 0.13.0: `DecisionSweep.promote`.
- Web 0.13.0: the Entities page.

### Added
- The Projects page shows the progress of all projects (MERIDIAN-276), in groups by system: done, stopped, in progress and where, not
  started; what waits on you; and the next step that only you can start. The server calculates it, and the project page, the Plans page
  and the landing page use the same answer. The page never waits for a tracker. `GET /projects`, `GET /projects/{id}`. Core 0.37.0, API 0.18.0,
  CLI 0.17.0, web 0.25.0.
- A project has a system, dependencies and a mark (MERIDIAN-277). "New project" asks for the system: one of the list, a new one, or "Not known
  yet"; the ratified TDD then decides. The research, the PRD draft and the runs on the TDD get its name. A project can depend on other projects: a
  circle is refused, and "Start wave" warns about each one that is not complete, but never blocks. "Mark as done" and "Stop the project" pause the
  development until you press "Open again" and then "Resume development". The page of a system lists its projects. `system_id` and `new_system` in `POST
  /documents`; `PUT /projects/{id}/system`, `POST` and `DELETE /projects/{id}/needs`, `POST /projects/{id}/mark` and `/reopen`; `needs` in the development
  answer, `projects` in the system answer. Migration 0058. RUNBOOK, "Projects". Core 0.37.0, API 0.18.0, CLI 0.17.0, web 0.25.0.
- The gate plants bugs in Swift packages too, with xcmutate (MERIDIAN-279), for XCTest and Swift Testing. Each changed package has its
  own run. It works only on macOS. The code of an app gets no bugs yet (MERIDIAN-288), and a package only for iOS gets none. An
  `xcmutate.yml` of the repo has no effect on it. A run of a Swift or an Xcode repo can now also write `xcmutate-*.log` in the temp folder
  of your account. New weakened-check findings: a deleted or silenced Swift test (`XCTSkip`, `XCTExpectFailure`, `withKnownIssue`,
  `@Test(.disabled("..."))`, `skipped = "YES"` in an Xcode scheme), `swiftlint:disable`, `swift-format-ignore`, `// xcmutate:disable`, and
  a change to `.swiftlint.yml`, `.swift-format`, an `*.xctestplan` or a config file of xcmutate. Core 0.36.0.
- Runs build and test iPhone and Mac apps (MERIDIAN-280). The build is in the sandbox. With the new switch "App tests" on the
  Settings page (`app_tests_outside_sandbox` in `[development]`, off by default), the command `meridian-app-test` lets Meridian run
  the unit tests outside the sandbox, in a new simulator or on this Mac. Such a test has the rights of your account: turn the switch
  on only for repos that you trust. It goes on only when no run works, and off at any time. The Xcode project must be in the base commit. The run page shows each start. The check proposal,
  the planner, the coder and the reviewers know the two steps. After the update, the runs of each repo with an `.xcodeproj` in the base
  commit can write the temporary names of Swift and Xcode in the temp folder of your account, also with "App tests" off, because
  `swift_temp_folder` is on by default. Some of these names are a UUID, which other programs also use. To stop this, set
  `swift_temp_folder = false`, or turn "Swift" off on the Settings page; then apps and Swift packages do not build in a run.
  RUNBOOK, "The tests of iPhone and Mac apps". Core 0.35.0, API 0.17.0, CLI 0.16.0, web 0.24.0.
- Runs build and test repos with Swift packages in the sandbox (MERIDIAN-278). On macOS Swift needs a few names in the temp
  folder of the account that runs `meridian serve`. A switch controls this: "Development" on the Settings page, or
  `swift_temp_folder` in `[development]`; it is on by default. Only a repo with a `Package.swift` in the base commit gets it. The
  check command of a Swift repo needs `--disable-sandbox`. The planner and the reviewers now know this rule, and the rule for
  C# with xunit v3. `GET` and `PUT /settings` have the new part `development`. Tradewind v0.24.0. Core 0.33.0, API 0.16.0, CLI 0.15.0, web 0.23.0.
- The gate plants bugs in C# files too, with Stryker.NET (MERIDIAN-275), for xunit (2 and v3), NUnit, MSTest and
  Microsoft.Testing.Platform. Each changed project has its own run, with the tests of all projects that refer to it. The machine of
  `meridian serve` needs the .NET SDK 10 or newer for this step. A `stryker-config` of the repo has no effect on it. New weakened-check
  findings: a silenced C# test (`Skip = "..."`, `[Ignore]`, `[Explicit]`, `Assert.Ignore`), `#pragma warning disable`, `[SuppressMessage]`,
  `[ExcludeFromCodeCoverage]`, a comment `// Stryker disable` (also in JavaScript), a change to
  `stryker-config.*`, and a line of `.editorconfig` that sets a check. Core 0.32.0.
- The gate plants bugs in Kotlin files too, with PIT (MERIDIAN-269), for Maven and Gradle, and for JUnit, `kotlin.test` and
  Kotest. A bug in code that only the compiler makes gives no finding. A bug in an `inline` function has no result: the note
  names the file. The machine of `meridian serve` needs Java 17 or newer for a Kotlin repo. Core 0.31.0.
- A run can build and test a C# repo (MERIDIAN-274): `dotnet build` and `dotnet test` with xunit, NUnit and MSTest.
  With xunit v3 or Microsoft.Testing.Platform, use `dotnet run --project <test project>`. A repo with a `*.csproj` in its base commit gets two
  permissions in the sandbox: local ports, and the certificate service of macOS, through which a program can send data
  out. Each other repo keeps its permissions. A list of your own in `allowed_domains` needs `api.nuget.org`.
  A run also no longer reads the password files of Maven, Gradle and NuGet, and the user secrets of .NET, in the home folder.
  Tradewind v0.23.0. Core 0.30.0.
- The gate plants bugs in Java files too, with PIT (MERIDIAN-268), for Maven and Gradle and for JUnit 3, 4, 5 and 6
  and TestNG. The build files do not change. The machine of `meridian serve` needs Java 17 or newer for a Java repo. The PIT
  settings of the repo have no effect on this step. A new `DoNotMutate`, `CoverageIgnore` or `@Generated` with no
  argument is a weakened-check finding. A file that says that it is generated gets no bugs, and the note names it.
  Maven 3.9 can now download in the sandbox: it takes one file at a time. Core 0.29.0.
- The gate plants bugs in Rust files too, with cargo-mutants (MERIDIAN-267). Each Cargo workspace of the repo has its
  own run. Code that the build leaves out on the computer of `meridian serve`, for example for Windows, gives no
  finding: the note names the file. The machine of `meridian serve` needs Rust 1.88 or newer for a Rust repo. A
  `.cargo/mutants.toml` has no effect on this step. A new `mutants::skip` is a weakened-check finding. Core 0.28.0.
- The gate plants bugs in Go files too, with Gremlins (MERIDIAN-266). Each Go module of the repo has its own run.
  The machine of `meridian serve` needs Go 1.27 or newer for a Go repo. A `.gremlins.yaml` has no effect on this
  step. Core 0.27.0.
- The gate plants bugs (MERIDIAN-240). A tool makes one small change on a changed line, for example `<=`
  to `<`, and runs the tests. A line whose bug no test catches is an Important finding: the coding agent
  adds a test or disputes it, and the reviewer answers the dispute. The tools are Cosmic Ray for Python
  and StrykerJS for JavaScript and TypeScript. Meridian fetches them at each gate; your repo does not
  change. The machine of `meridian serve` needs `uv` for a Python repo and Node with `npx` for a
  JavaScript or TypeScript repo. If a tool is missing, the note says "not done" and the gate goes on.
  The gate now needs `srt` for each repo while the planted bugs are not off, also for one with no check command.
  New settings in `[development.planted_bugs]`: `severity`, `max_minutes`, `max_bugs` and
  `max_findings_per_file`; `severity = "off"` turns the step off. New metrics and a new panel: import the
  dashboard file again. See `docs/RUNBOOK.md`, "The planted bugs".
- A low-level TDD can state a rule that is always true (MERIDIAN-240): an Integration Scenario of the kind
  `rule`. The coding agent proves it with a test on generated inputs (Hypothesis, fast-check), and adds
  the library to the development dependencies of the repo. Document model v32; documents that exist stay
  on their version. Core 0.26.0; CLI 0.14.0.
- An improvement of the review prompt also reviews TDDs and your own documents (MERIDIAN-264). There are
  seven control documents, two of them TDDs. At its start it reads your judged PRDs, FRDs and TDDs: the
  newest one of a type takes the place of a control document in the check, or is added to the learning
  (`docs/components/prompt-improvement.md` §3). Their text goes only to the agents of your settings.
  With the seven documents one improvement takes about 3 hours and about 2.3 times the usage of before.
  A value that an agent invented counts as a question with no options. Core 0.25.0; CLI 0.13.0;
  Web 0.22.0.
- You approve or refuse the better text of an improvement on the page "Prompts", and "Use this version"
  goes back to an approved text or to the file (MERIDIAN-260). The next review uses it, with no restart.
  With `[agents] improve_start = "automatic"` an improvement starts by itself when it is ready. After an
  approval the count of the new reviews starts again. Migration 0057.
- The button "Evolve" at the top of each page starts an improvement of the review prompt, and the page
  "Prompts" shows it: the step, the texts tried, the comparison with the current text, and the changed
  words (MERIDIAN-259). New settings, also on the Settings page:
  `[agents] improve_after` (10) and `improve_rounds` (12). New routes: `GET /prompts/review`,
  `GET /prompts/review/readiness`, `POST /prompts/review/improvements` and `POST …/{id}/stop`.
- An improvement of the review prompt runs in `meridian serve` and is recorded (MERIDIAN-259). Migration
  0056: the table `improvements`. It has traces, metrics and log lines as a run has, and its own row on
  the Grafana dashboard; the panels of the runs do not count it. The dashboard also shows the
  evolution score, for the current text and the new ones, and the version of each prompt that is in use
  (metrics `meridian.evaluation.score` and `meridian.prompt.info`). Import the dashboard file again.
- The appraisal (MERIDIAN-256). After a round, an agent says what each item that an agent raised was
  worth, what the review did not ask, and which problems it missed. It runs in the background when the
  next review starts, at Ratify and at a start of Meridian; it takes no run lock and changes no document.
  The page "Review quality" shows the counts for each review and each prompt, and the owner can correct
  a result. The results are not compared with the owner's answers yet, and the page says so.
  `[agents] appraisal` (on by default; also on the Settings page) turns it off, and
  `[agents.verbs] appraise` sets its profile: give it another model than `review`. The cost is about one
  session for each review. Declaration v31: `owns` and `next_writer` for each document type.
  Migration 0055: the table `appraisal`, `thread.session_id`, `agent_session.declaration`.
  `GET /review-quality`, `PUT /review-quality/{appraisal_id}/correction`. See
  `docs/components/appraisal.md`. Core 0.24.0; API 0.15.0; CLI 0.12.0; Web 0.21.0.
- A Grafana dashboard, `grafana/meridian.json` (MERIDIAN-252): successes, errors and the 95% time of
  requests, runs, agent turns, tools, database and outgoing calls, the page load, the processor and the
  memory, and the way from an error to its trace and log lines. See `docs/RUNBOOK.md`, "The dashboard".
- Session history, traces and logs (MERIDIAN-247). The table `agent_session` has one row for each
  agent session of each run, coding and code review included: its prompt files with version and
  hash, turns, outcome, tokens, cost and trace id. Migration 0054. `meridian serve` can send one trace
  for each run to a server that accepts OTLP (such as Grafana Cloud) and its agent part to LangFuse,
  and its log lines to the first. Each is on only when its address is set. Text (prompts, answers,
  tool inputs and results, error messages) goes to an address only with its switch:
  `MERIDIAN_OTEL_TEXT=1`, `MERIDIAN_LANGFUSE_TEXT=1`. Tradewind 0.22.0 sends them
  (`setup_telemetry`). See `docs/RUNBOOK.md`, "Session history, traces
  and logs". Core 0.22.0; CLI 0.10.0.
- System traces (MERIDIAN-248). With the OTLP address set, `meridian serve` also sends the spans of
  each request (it continues the trace of the portal), of each database query, of each call to GitHub
  and Plane, and of each loaded document; a request that starts a run names its run id. The
  portal sends its page load, its `fetch` calls and its page-load events (LCP and the others)
  through `POST /telemetry/v1/traces` and `/v1/logs`; the API passes them on with the key of
  `serve`. New metrics: `db.client.operation.duration`, `http.client.request.duration` (also for a
  call with no answer, with `error.type`). LangFuse gets none of these. See `docs/RUNBOOK.md`, "What
  each address gets". Core 0.23.0; API 0.14.0: `GET /telemetry`, `POST /telemetry/v1/traces`,
  `POST /telemetry/v1/logs`; CLI 0.11.0; Web 0.20.0.
- Metrics (MERIDIAN-253): with the OTLP address set, `meridian serve` also sends how many requests,
  runs, agent turns and tool calls there are, how long they take and which fail, and the load of the
  processor and the memory, of the machine and of `serve`. `OTEL_METRICS_EXPORTER=none` switches
  them off. See `docs/RUNBOOK.md`, "Metrics".
- Principles, readers and "New decision" (MERIDIAN-239). A decision can apply to "Everything", and it
  names who reads it: design, code, or both. Research, documents and their reviews read the decisions
  for design; coding runs and the check of the code against the decisions read those for code; plans
  read both. A decision from before is for both. The fields "Applies to" and "Who reads it" are in each
  form that puts a decision in force. "Not pinned" no longer lists a decision for everything. "New
  decision" on "Waits on you" and on "All" records a decision that a person writes: it is in force at
  once, `POST /decisions`. A finding of plan work and a design gap of a coding run about a decision give
  the text of its rule. `GET /decisions/scopes` starts with "everything".
  See `docs/components/decisions-pages.md`, sections 9 and 11.
  Core 0.21.0; API 0.13.0; CLI 0.9.14; Web 0.19.0.
- The code review checks the change against the decisions (MERIDIAN-223). A new step, with its own
  agent session, judges the change of a work order against all promoted decisions that apply to it.
  It runs with the first review, at the PR review when the code changed, after a fix round that
  fixed a decision finding, and when a decision of an open finding changed. Code that does not obey a
  decision is a finding with the source `decision`. The agent fixes the code or disputes the finding.
  A finding that waits for you has three acts on the work order page, in the section "Decisions":
  send it back to the agent, change the decision, or defer it with a reason. "Merge" is off until each
  decision finding is closed. "Check again" runs a check that failed.
  See `docs/components/decision-check.md`.
- "Change this decision" (MERIDIAN-223). The page of a promoted decision in force has a form: the new
  decision replaces the old one, replaces a part of it, or supplements it. It is in force at once.
  `POST /decisions/{id}/revision`.
- Deferrals (MERIDIAN-223). A deferral permits one difference between code and a decision, for one
  repository. The coding run reads the open ones as "Known exceptions". The page of a decision has
  the section "Code that does not obey it", with "Close". `GET /decisions/{id}/deferrals`,
  `POST /deferrals/{id}/close`. Migration 0053.
  Core 0.20.0; API 0.12.0; CLI 0.9.13; Web 0.18.0.
- A run reads the promoted decisions that apply to it (MERIDIAN-222). `RunDecisions` selects the
  decisions of the run's modules and systems, and the not-pinned ones, all pages (the limit of 50
  is gone). The review and the research read them; the authoring prompts (revise and its actions,
  the PRD draft, extract) and the brief of a coding run get a part "Decisions in force" with the
  rule to obey them. The text for "no promoted decision" in a review is now: "Binnacle holds no
  promoted decision that applies to this document." The plan and the integration plan read the
  decisions of their parent's scope when a run writes, fixes or reviews them, and so does the
  review of all plans; a design item that does not obey a decision gets a finding on the parent.
  A coding run that cannot obey a decision stops with a design gap that names it.
  Core 0.19.0; API 0.11.1; CLI 0.9.12.
- Discard a decision (MERIDIAN-238). `POST /decisions/{id}/discard` with
  `{"reason": ...}` takes a promoted decision in force out of force with no successor (Binnacle
  `retire`, binnacle-core 0.8.0; final). 204; 409 "Only a promoted decision in force can be
  discarded."; 422 "Give a reason."; 404. The page of a decision (`GET /decisions/{id}`) has
  `discarded` (`at`, `reason`) and the state `discarded`. In the portal, the Discard button on
  each row of the Not pinned view opens a form with a required reason; the page of a discarded
  decision shows the day and the reason. The Domains list and its count leave out an open domain
  proposal when all its decisions are discarded. Core 0.18.0; API 0.11.0; Web 0.17.0; CLI 0.9.11.
- Check I8 `criterion-no-path` (MERIDIAN-237). The gate of the integration plan names each
  acceptance criterion of the FRD that has no path to a work order. Example: the FRD has
  REQ-PRI-004. Each of two low-level TDDs assumes that the other realizes it. The gate says:
  `AC-PRI-004.1 has no path to a work order: no ratified low-level TDD realizes REQ-PRI-004`.
  Core 0.17.0.
- "Not pinned" and the one-time pass (MERIDIAN-234). The view "Not pinned" lists the long-term
  decisions in force that name no system and no module, grouped by what the agent proposes they
  apply to. "Propose" starts one agent pass (action `pin-propose`) that stores a proposal, a domain
  and a reason for each decision; it changes no decision. Approve and Change record the decision
  again with the chosen scope and domain in one call (`POST /decisions/{id}/scope` takes an optional
  `domain`). No Skip and no Discard (Discard is MERIDIAN-238). Migration `0052-pin-proposals`.
  Core 0.16.0; API 0.10.0: `GET /decisions/unpinned`, `POST /decisions/unpinned/propose`; Web
  0.16.0; CLI 0.9.10.
- Decisions of a PRD and an FRD (MERIDIAN-233). Document model v30 gives the PRD and the FRD a
  Decisions section (`PD-...`, `FD-...` items, with a settle rule). Ratification of a PRD or FRD
  records its decided items with a domain proposal and no scope. Such a decision shows "Waits for
  a design" and cannot be promoted until the TDD of its project is ratified; the decisions run of
  a ratified TDD proposes what each waiting decision applies to (`WAITING:` records). The review
  prompt and the gate of a PRD or FRD carry no "cannot check" design lines. Core 0.15.0; API 0.9.0:
  `waits_for_design` on the rows of `GET /decisions/waiting`, and promotion is refused with 422
  "This decision waits for a design."; CLI 0.9.9; Web 0.15.0.
- The "All" view, the page of one decision and "Change what it applies to" (MERIDIAN-232).
  Decisions, "All" lists the promoted decisions in force with filters for domain, system and
  module. The page of one decision shows its text, scope and relations (direct ones only). A
  promoted decision in force can change its systems and modules; this makes a new decision that
  replaces the old one. Core 0.14.0; API 0.8.0: `GET /decisions/all`, `GET /decisions/{id}`,
  `POST /decisions/{id}/scope`; CLI 0.9.8; Web 0.14.0.
- The promotion flow (MERIDIAN-231). A swept decision of a TDD or a low-level TDD is promoted in
  Decisions, "Waits on you", with one form: what it applies to (systems and modules), the domain,
  and the relation to an earlier decision (`new`, `replaces`, `partially_replaces`,
  `supplements`). The decisions run proposes the scope and the relation (labels `APPLIES TO`,
  `RELATION`, `PART`; checks `decisions-applies`, `decisions-relation`); a document with no
  scope gets none of them. Promotion is one Binnacle `promote_refined` call; the relation
  executes in the same transaction (Binnacle 0.7.0, BINNACLE-1). The document page links to
  Decisions. Prompts: decisions system prompt v6 and decisions prompt v3. Migration
  `0051-decision-proposals`. Core 0.13.0: the package `application/decisions`. API 0.7.0:
  `GET /decisions/waiting`, `GET /decisions/scopes`, `GET /decisions/{id}/targets` and
  `POST /decisions/{id}/promotion`. CLI 0.9.7. Web 0.13.0. Limit: a PRD or FRD yields no swept
  decision yet (MERIDIAN-233).
- Decision domains (MERIDIAN-220). The decisions run gives each decision a registered Binnacle
  domain (`DOMAIN`), and can propose a new one (`NEW DOMAIN`, `DEFINITION`, `WHY NEW`); the check
  refuses a domain that is not registered, a new name that exists already or has a bad form, and
  a proposal that lacks a line. A proposal is `open` until a person approves it as a new domain
  (`approved`) or uses an existing domain (`replaced`). Until then the decision stays in the
  nearest registered domain. Promote and Decline are refused (409) while the proposal is open; at
  Promote the decision moves to the settled domain when it differs from the recorded one. Runs read
  the decisions of all domains. A new page, Decisions, Domains, lists the domains and the open
  proposals, and a person can change a definition. A domain name is permanent. Limit: adding a
  domain by hand and deactivating a domain are not built. Decisions system prompt v5 (the first prompt, `decisions.md`, is version 2); migration
  `0050-domain-proposals`. API 0.6.0: `GET /domains`, `POST /domains/proposals/{id}/approve`,
  `POST /domains/proposals/{id}/use-existing` and `PUT /domains/{name}`. Core 0.12.0, CLI 0.9.6,
  web 0.12.0.
- Planned systems and modules (MERIDIAN-229). A TDD names the system of its design (`system`,
  `system_op`: `existing` or `new`) and, for each component, its module (`module`, `module_op`).
  This is declaration v29; a document keeps the version that it was written with. Ratify refuses
  an `existing` name that Systems does not have. At ratification a new name becomes a planned system, or a module
  in the state `proposed` that becomes `planned` when the person confirms it. A planned system
  waits for the person's confirm; a module whose repo is new has no repo until the person gives
  it one, and a repo name is never matched silently. A scan joins a
  planned module with its code only in a repo that is one module; in another repo the person links
  them. The placement step makes the planned entries after the ratification: state A (ratified,
  Systems has no record) repeats until state B (Systems has the record), and the page of the TDD
  has a line about it, with "Try now" after a failure. Tickets and coding runs wait for state B.
  Migration `0049-planned`. API 0.5.0: `POST /systems/{id}/confirm`, `PUT /modules/{id}/repo`,
  `GET /documents/{id}/placement` and `POST /documents/{id}/placement/try`. Core 0.11.0, CLI
  0.9.5, web 0.11.0. A TDD of v27 or v28 stays valid and its work orders start as before.
- Modules (MERIDIAN-219). A module is a part of one repo. It is a service when other deployed
  software can call it (the scan counts its inbound endpoints), and a library when not. The scan
  proposes modules; a person confirms, edits, adds by hand, links or retires them. "Not a module" is
  remembered: the next scan does not propose that module again.
- The Systems part has three views: Systems (each system and its modules), Modules (the modules of
  each repo, with their kinds, systems and states) and Repos (each repo, its check command and the
  Scan button). The page of one system lists its modules; "Add modules" adds confirmed modules.
  The planned systems and modules from a ratified TDD are built in MERIDIAN-229.
- The Research section of the document page is readable (MERIDIAN-117): the claims are in groups
  by subject, the status of a claim is in words, and the source is a link (a web page, or
  the lines of a code cite on GitHub). An address that is not `http` or `https`, or that has a user part, stays
  text. No change of the API.
- A live test of the whole development flow on real GitHub, from the start of a wave to the merge
  (MERIDIAN-203). The live test of the verdict now waits until GitHub reports the status that
  Meridian wrote. No product change.
- Findings proven by a run (MERIDIAN-170). Each reviewer session before and after the PR gets the tool
  `run`: a command and new files, in the run's clone at the head, under `srt`, with `.git` read-only.
  After it the clone is at its head and the files are gone. One command has at most 10 minutes, all
  commands of a session 25. A finding can have a `proof` (the run, the output line and the expected
  result); code checks that the line is in that output. A failed check keeps the finding and its
  severity, with the reason. The proof goes to the verifier, the coding agent, the re-review, the dispute
  answer, the PR text, the API and the work order page ("Proven by a run"). The verifier drops a proven
  finding only with the reason why the proof is wrong (`proof_wrong`). A proof changes no severity and
  no verdict. The session of the review brief has no `run`. A check command of the gate now also ends
  when its shell ends: a background child that holds the output no longer holds the gate. No migration.
- The red proof at the gate (MERIDIAN-169). The coding agent gives the `command` of each test of a
  proof scenario. In each gate, after the check commands, Meridian runs each command on the new
  code, then on the code before the change (in the clone, under `srt`, with the test files at the
  head). A command that exits 0 on the old code is a `gate:red-proof` finding, with the output of
  that run; a command that fails on the new code is a `gate:proof-command` finding. The gate adds
  the note "Red proof: n of m tests failed on the code before the change." A fix round gives a
  `proof` list that replaces the changed entries of the report. The reviewer answers a dispute of
  `gate:red-proof` (a refactor, or a test that cannot run on the old code); a dispute that the
  reviewer accepted is never raised again. A known `gate:*` finding takes the check's new text.
  After a hard stop, `meridian serve` puts a clone back from the old code. A report with no commands
  gives "Red proof: not done" and no finding. No migration.
- Merge, note and close from the work order page (MERIDIAN-178). "Merge" squash-merges the head that
  the page showed, after a fresh read of the PR. With open findings, a missing test or a failed PR
  review it asks first and records them as overruled; red CI (in a repo with no CI: a
  failed check command) and a conflict keep it off. "Add a note"
  sends the owner's words to the agent as an Important finding and gives one fix round, also past the
  cap. "Resolve the conflict", "Fix the CI" and "Fix the checks" ask for one more round when the agent
  did not fix them. "Close the PR" puts the reason on the PR and on the ticket. After a merge or a
  close, from the page or on GitHub, one end step runs: the ticket (completed after a merge, a comment
  after a close), the run folder (deleted, MERIDIAN-172), the run's state; then the next wave starts
  when it can. Migration 0045 adds `asked` to `dev_run`.
- The PR review (MERIDIAN-174). Each PR gets one review before its first fix round. A `pr_open`
  run with no review takes a free slot first (before fix rounds, `coded` and `waiting` runs) and
  goes to the new state `pr_review`. Code picks the lenses (`correctness` and `spec` always;
  `security`, `data` and `concurrency` by patterns over the changed files, the changed lines and
  the work order items). The lenses run at the same time. Code checks each finding, then one
  verifier keeps or drops it, sets its severity and groups duplicates. Findings have the source
  `reviewer:<lens>` and the stage `pr`. Important findings start fix rounds; Pre-existing ones
  never do and never count in the verdict. The verdict stays `checking` ("The PR review has not
  run yet") until the review ran; a failed review is the first reason of the verdict ("The PR
  review failed: <reason>") and is tried again on a new head only. The re-review of each fix
  round checks the open lens findings. A dispute of a lens finding goes to that lens. A restart
  runs an interrupted review again. Migration 0043 adds `pr_review_sha` to `dev_run` and
  `pr_review` to the state check.
- The loop after the PR (MERIDIAN-173). The coding agent now fixes red CI and a conflict on an
  open PR. A `pr_open` run with the verdict `has_issues` on its head and an open Important
  finding (stage `pr`) takes a free slot before `coded` and `waiting` runs, and goes to
  `fixing` for one round. A round resets the clone to the PR head, merges the base when there
  is a conflict (the agent finishes it), runs the coding session, scans for weakened checks,
  re-reviews the round's commits, pushes (never forced) and goes back to `pr_open`. Rounds 1
  and 2 resume the session; rounds 3 to 5 start a new session one tier above the tier of the
  PR. The cap is 5 rounds after the PR; after it, open findings wait for you at the merge. A
  repo with no CI gets a gate pass on a head that has none (no session, not a round). A round
  that fails or pushes nothing goes back to `pr_open`; a run with a PR is never `failed` or
  `interrupted`. A restart moves a `fixing` run with a PR back to `pr_open`. "Start again" is
  not offered for a run with a PR ("The run has an open PR"). The page shows "fixing - round n
  of 5 after the PR · <tier>". The poll also makes a finding of a red CI run with no failed job,
  and reads a missing CI log once more. Migration 0042 adds `rounds_post` and `tier_pr` to
  `dev_run`.
- The PR verdict (MERIDIAN-155). The poll (every 60 s) reads each open PR of a run, its Actions
  runs and its commit statuses, and gives it a verdict by code: `checking`, `passes` or
  `has_issues`, with its reasons. Meridian writes it on the PR as the commit status
  `meridian/review` and as one comment that it edits. Each failed CI job is an Important finding
  (stage `pr`) with the job's log tail (80 lines at most). A branch that is behind or in
  conflict gets the base merged in the run's clone and pushed, never forced; a conflict is a
  finding that names the files. A PR merged or closed on GitHub makes the run `merged` or
  `closed`. A `pr_open` run whose work order leaves the plan stops, and Meridian asks on the PR
  to close it. Migration 0041 adds `verdict`, `verdict_sha`, `verdict_reasons`,
  `verdict_comment_id`, `merged_by` and `merged_at` to `dev_run`. The Plans page shows
  "checking", "passes" or "has issues" for an open PR. The GitHub token needs more permissions:
  see the RUNBOOK ("`[[trackers]]`"). A live test against the real GitHub API
  (`tests/live/test_pr_verdict_live.py`) runs only with `MERIDIAN_LIVE_GITHUB_REPO` and
  `MERIDIAN_LIVE_GITHUB_TOKEN`.
- The review before the PR (MERIDIAN-154). A `coded` run takes a slot for its review; a
  reviewer (one tier above the coder, never below Sonnet) finds problems, the coder fixes them
  in rounds, a gate runs the check command and the scanners (`srt`, `gitleaks`, `semgrep`,
  `pip-audit`), and Meridian pushes and opens the PR. New run states: `review`, `fixing`,
  `gate`, `pr_open`. The Plans page shows them, and the PR number as a link. API: a run has
  `pr_url`. Install the tools: see the RUNBOOK ("The coding run").
- A coding run can build a Maven or Gradle repo (MERIDIAN-168). Java does not read the sandbox's
  `HTTPS_PROXY`, so the agent's shell runs `java-proxy.sh` (`CLAUDE_ENV_FILE`) before each
  command; it writes the proxy into the run's Gradle and Maven settings. The default
  `allowed_domains` add `plugins-artifacts.gradle.org`, `github.com` and
  `release-assets.githubusercontent.com` (the Gradle download and plugins). Tradewind v0.19.0:
  a run of a repo with Gradle at its root sets `allow_local_binding` (Gradle's file locks). On
  macOS that also opens every local port of the machine to the agent, so no other repo gets it.
- A work order has a tier (MERIDIAN-152). Declaration v28: a work order of a plan has `tier`
  (`small`, `standard` or `complex`) and `tier_reason`. The plan agent gives them (`plan.md`
  version 5). A fix run gives them to a work order that it adds or changes.
- The work queue holds the tier and the reason of each component work order; with no tier in the
  plan it is `standard`. An integration work order has none. Migration 0038 adds `tier`,
  `tier_reason` and `tier_set` to `work_queue_entry`; a component row made before is `standard`.
- API: `POST /documents/{tdd_id}/queue/tier` sets the owner's tier, and a rebuild keeps it. Each
  queue entry has `tier`, `tier_reason` and `tier_set`.
- The Plans page: the work queue shows the tier of each work order with its reason, and you can
  change it there. The coding run uses it (MERIDIAN-153).
- The check command of a repo (MERIDIAN-151): after a scan, a proposer (an agent turn, set with
  `SystemsService.set_proposer`) may propose the one command that runs the repo's checks; the
  owner confirms it with `PUT /systems/{id}/repos/{id}/check`. A proposal never changes a
  confirmed command, and a failed proposal never fails the scan. The scan reads the check files
  (`README*`, workflows, `CLAUDE.md`, `AGENTS.md`, `Makefile`, `pyproject.toml`, `package.json`)
  from the clone, follows no symlink and cuts each text at 20,000 characters. Migration 0037
  adds `check_command`, `check_proposed`, `has_ci` and `check_confirmed_at` to `system_repo`; a
  new repo URL clears them. `RepoOut` gains these fields and `check`. The system's page shows
  each repo's check command with its state; "Check command" opens a form to edit and confirm it.
- The verb `check-propose` (agent type `researcher`, a session verb: a profile name only) is the
  proposer. One turn with no tools and no web, 300 s, one repair turn for a command of more
  than one line. The same check files as the last good proposal make no new turn (a failed one
  is tried again). The scan also names each lock file at the root (`uv.lock`, `poetry.lock`,
  `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`) with no text, so the agent can use
  `--frozen` or `npm ci`. The stored proposal has no `user:password@` and no local path.
- A repo shows "proposing the check command" (`check.proposing`) from the saved scan until the
  turn ends; the page reads on, so the proposal appears with no reload.
- The coding run (MERIDIAN-153). "Start wave N" on the Plans page starts a coding agent for each
  work order of the wave. The verb is `code` and the agent type is `coder`. The profile comes
  from the tier. Each agent works test first in its own clone and commits. It never pushes.
- A wave must be complete before the next one starts. "Start wave N" is for the lowest wave that
  is not complete.
- A run is `waiting`, `coding`, `coded`, `stopped`, `failed` or `interrupted`. `coded` means the
  run waits for the review (MERIDIAN-154). "Start again" continues a stopped, failed or
  interrupted run in the same clone. Meridian writes the brief again from the current record.
- A design gap stops the run. Meridian raises one blocking item on the low-level TDD. The
  owner's answer goes into the next brief.
- The owner can pause and resume development of a TDD. A restart makes each `coding` run
  `interrupted`.
- `meridian.toml` has `[development]`. `work_dir` is an absolute folder outside every Git
  repository. `parallel` is the number of runs at the same time (default 2). `allowed_domains`
  are the hosts that the agent can reach (default: the Python, npm and Gradle registries).
  `[development.coder]` gives a profile for each tier. Each profile has the backend `claude`.
- The shipped limits of the verb `code` are 60 minutes and 400 tool calls. `[agents.types.coder]`
  replaces them. The Settings page keeps `[development]`. Edit it in the file only.
- Migration 0039 adds `dev_queue`, `dev_run` and `dev_event` (the record of each event of a
  run). Each work order has one run that is not `merged` or `closed`.
- The clones: each repo has one bare clone,
  `work_dir/repos/<repo name>-<first 8 of the repo id>.git`. It has only the base branch,
  fetched by URL. Each run has one full clone, `work_dir/runs/<run id>/repo`, made with
  `--no-hardlinks`. Beside it are `brief.md`, `report.md`, `record/` (the full low-level TDD,
  TDD, FRD and PRD) and the caches.
- The commits use the owner's git identity and `commit.gpgsign=false`. Meridian names the git
  folder in each command. It reads a clone only when the git config of the clone has only the
  keys that Meridian and `git clone` write. A repo with submodules, or a tool that writes
  `core.hooksPath`, makes the run fail with "The git settings of the clone changed."
- The agent cannot run `git push`, `merge`, `rebase`, `commit --amend`, `reset --hard`,
  `branch -d`, a checkout of the base branch, `git config` or `gh`. It cannot read the
  credential folders. It can reach only `allowed_domains`. Each refusal is an event of the run.
- API: `GET /documents/{tdd_id}/development`, `POST …/development/start`, `…/pause`, `…/resume`
  and `…/runs/{run_id}/again`. `POST /documents/{tdd_id}/queue/tier` answers 409 "The run has
  started" for a work order that has a run that is not `merged` or `closed`.
- The Plans page shows each run: its state, tier and profile, the minutes and commits of a coding
  run, and the link to the design-gap item. It has "Start wave N", "Pause development" and
  "Resume development".

### Changed
- A repo is independent of systems, and a system is a list of modules (MERIDIAN-219). A module can
  be in more than one system. The Scan button moved to the Repos view; it scans each repo that needs
  a scan. Migration `0048-modules`: each old module becomes a proposed module with a note of its old
  system, and no system has a member until a person confirms the module; a repo name that two
  systems used gets `-2` (the older system keeps the name). Each repo needs one new scan for the
  module facts. API 0.4.0: the repo routes are under `/repos` and the module routes under
  `/modules`; the routes under `/systems/{id}/repos` are removed. The Systems text of a TDD run lists
  the systems with their modules, then all repos.
- The evidence, the review of all plans and the run records are classes of their own
  (MERIDIAN-213). `EvidenceService` (`authoring/evidence.py`) and `PlanReviewService`
  (`authoring/plan_review.py`) have their methods; callers use `service.evidence` and
  `service.plan_review`. `RunRecords` (`authoring/runs.py`) is a base class of `AuthoringService`,
  so the run methods are called as before. No change of behaviour, of a route or of the database.
- The research is its own service (MERIDIAN-212). `ResearchService` (`authoring/research.py`) has the
  research methods; callers use `service.research`. The content rules that need only the declaration
  are functions in `authoring/content.py`, and the reads of a document's parents and of a TDD's
  documents are in `DocumentReads`. No change of behaviour, of a route or of the database.
- The first prompt of a review comes from a table of parts (MERIDIAN-214). Each of the eight parts
  is a small class in `_REVIEW_PARTS`; a new part is one class and one entry. `run_review` went from
  262 lines to 62. Tests compare the prompt of 12 cases with records of the code before the change:
  no prompt text changed.
- One settings object for the runner (MERIDIAN-215). The 11 switches and limits of `DraftRunner` are
  the frozen `RunnerSettings`, with the same defaults; the runner and its run classes read it, and
  `build_runner` makes it from the configuration. No change of behaviour or of the configuration file.
- The work queue is its own service (MERIDIAN-197). The shared reads of documents are
  `DocumentReads`; development and tickets state the methods that they need of the documents. No
  change of behaviour, of a route or of the database.
- Tradewind v0.19.2 (MERIDIAN-207). The first open of a session store asks no name server: on a machine
  whose name server does not answer, it took 106 s. A store path with `#`, `?` or `%` works.
- Indexes for the reads of one document or one development run (MERIDIAN-202). Seven reads scanned
  the rows of all documents. With 1,000 documents, the messages of a document and its latest
  evidence checks took 32 ms each; now they take 4 ms and 3 ms. Migration 0046 also removes
  `evidence_check_place`, an index that no query used.
- CI runs without Postgres (DEC-0015, amended). The tests that need the database skip there and run
  in the local gate, `scripts/check.sh`.
- The packages of `meridian.application` have one dependency order, checked in the gate
  (MERIDIAN-195, DEC-0027). A second check stops the import of a private name from another package.
  The evidence cite form moved to `application/docmodel/evidence.py` and
  `application/tickets/model.py` to `application/trackers.py`. No change of behaviour.
- One table of the agent's actions (MERIDIAN-200, DEC-0028). Each action has one entry with its agent
  type, limits and status words; an action that writes to a document also has its own steps there. A
  new writing action is one entry. No change of prompts, checks or settings keys.
- Migration 0047 removes the list of action names from the database (`agent_run.verb`), so a new action
  needs no migration. The service refuses an unknown name before it writes the run.
- API: a run has `doing`, `noun` and `next_follows`. The portal reads its status words from them.
- One entry for each ticket system (MERIDIAN-201): its link form, its names on the page, its ticket
  adapter and its pull request adapter. A new system is its adapter and one entry. No change of
  `meridian.toml` or the database. "No GitHub token for <host>" is now "No token for pull requests
  on <host>". API: a ticket has `ticket_name`.
- Faster pages (MERIDIAN-128). Each page request has a local cache, so a page never sends the same
  query to Meridian's tables twice, and a read sends no `BEGIN` and no `COMMIT`. The document list
  reads the working runs in one query, not one for each document. On a test project with 3 components: the plan page 48 ms to
  8 ms, the TDD page 30 ms to 7 ms, the components page 31 ms to 6 ms, the document list 3.6 ms to
  0.8 ms. No change of a response.

### Fixed
- A `lookup` run shows "The agent is looking up a fact…", not "The agent is drafting…" (MERIDIAN-200).

## [0.9.0] - 2026-12-08

### Added
- Tickets from the work queue (MERIDIAN-145). `meridian.toml` has `[[trackers]]`: a Plane or
  GitHub host (`host`, `kind`, optional `api_url`) with its token from `token_file` or
  `token_command` (for example `["gh", "auth", "token"]`). Trackers and tokens are read once at
  `meridian serve` start.
- The `IssueTracker` port (`create`, `find`, `block`, `read_status`, `comment`, `close`) with a
  Plane adapter and a GitHub adapter. Migration 0036: `ticket_link`, one row for each work
  order and target, written before the create call so a lost reply cannot make a second ticket.
- "Make tickets": one ticket for each wave work order of a TDD's queue, in the issues link of
  its repo (else its system's); an integration work order goes to the system's. A work order
  with no target is skipped with its reason. A blocked-by link is native when both tickets are
  in one tracker and the tracker accepts it, else the comment "Blocked by <url>". A comment
  says when a work order left the plan, changed, or moved to another target; the old ticket of
  a moved work order is closed only when work has not started.
- API: `GET` and `POST /documents/{tdd_id}/tickets`.
- The Plans page: "Make tickets" in the work queue section, with a question in the page and a
  ticket column.

### Changed
- "Rebuild the work queue" is refused while tickets are being made.

## [0.8.0] - 2026-12-07

### Added
- Repo names (MERIDIAN-144). Each repo of a system has a short name (lower-case letters, digits
  and `-`, one only in its system). Migration 0035 fills the name of a repo made before from the
  last part of its URL without `.git`; a clash gets `-2`, `-3`. The repo form and the routes
  take an optional `name`; with none, the URL's last part is used on add and the current name
  stays on change.
- Declaration v27: a TDD's Design Summary has `system`, the system that the design changes; each
  component has `repo` and `repo_op` (`existing` or `new`); the low-level TDD's Parent TDD link
  has `repo`, which Meridian copies from the component when it starts the low-level TDD.
- Ratify checks the system and the repos. A missing system or repo is refused with "Name the
  system that this design changes" or "Name the repo of <component>". Ratify also refuses "No
  system named <name> in Systems", "<component>: no repo named <repo> in <system>; add it to
  the system or mark it new" and "<component>: <repo> exists in <system>; mark it existing".
  A v26 TDD has none of these checks.
- The design, design-details, answer and fix runs on a TDD, and the owner's revise, see the Systems list (each system with its repos) and how to name
  the system and the repo of each component (`systems.md`; `design.md` version 21).

## [0.7.0] - 2026-12-07

### Added
- Systems and architecture scans (MERIDIAN-139). A system is one or more Git repos and the link
  where their issues go; each repo can have its own issues link. Migration 0034: `system`,
  `system_repo`, `repo_scan` and `repo_document`. Only names and URLs are stored: no secret and
  no local path. A public repo is read over `https://`; a private repo over SSH with the host's
  key (no token, owner decision A). An `https://` URL with a user or password is refused.
- The scan. Scan on a system's page is on when a repo was never scanned, its last scan failed,
  main moved or the Sextant version changed; a press asks in the page first. Meridian scans one
  repo at a time in the background: a depth-1 clone into a temporary folder, the install of its
  dependencies (`uv sync --frozen` or `uv pip install`; Gradle and Maven may download), then
  Sextant's command as a separate process (`module analyze`, `render` and `enrich` for each
  module), within the time cap of `[agents]`. A successful scan replaces the repo's Markdown
  documents in one transaction; a failed scan keeps the last good ones. A failed install or
  `enrich` does not fail the scan: the repo shows "Dependencies not installed: …" or "AI
  descriptions: …". Git never waits for a person (`GIT_TERMINAL_PROMPT=0`,
  `ssh -o BatchMode=yes`). A restart fails a queued or running scan.
- `[sextant]` in `meridian.toml`: `command` (a list) and `profile` (a claude profile, or a
  langchain profile with an Anthropic model, for `enrich`). With no table, Scan is off.
- The `systems` routes: `GET`/`POST /systems`, `GET`/`PUT`/`DELETE /systems/{id}`,
  `POST /systems/{id}/repos`, `PUT`/`DELETE /systems/{id}/repos/{repo_id}`,
  `POST /systems/{id}/scan` (202, or 409 with the reason) and
  `GET /systems/{id}/repos/{repo_id}/documents/{doc_id}`. CORS allows `DELETE`.
- The Systems pages: the systems list, a system with its repos table, the scan confirmation
  and the status line while a scan runs; and the document page, with a contents list, the
  Markdown (raw HTML shows as text), each Mermaid block drawn in the house colours, and Export
  as Markdown.

## [0.6.0] - 2026-12-07

### Added
- The review of all plans (MERIDIAN-132). The "Review all plans" run on the Plans page reads the
  TDD, the component plans and the integration plan together and records its findings as items on
  the document that must change. The integration plan's Ratify waits for a current review with no
  blocking finding. The Work queue section shows why the work is not ready. Ids in the findings
  link to the items in every document above (MERIDIAN-136).

### Fixed
- A component plan no longer starts a second plan run while the first run's suggestion waits
  (MERIDIAN-134). The start refuses with "The plan has a suggestion that waits on you: accept
  or reject it first", and the document page does not show "Write the plan" then.
- The Plans page's integration plan section no longer says "It can start when the TDD is
  ratified and every component has a ratified plan." when every component plan is ratified
  (MERIDIAN-133). It shows the start rule's reason once, with a link to the TDD, and the off
  button points at that line. `/components` reads the work queue's sources once, not two
  times.
- An integration plan's review and fix prompts no longer say what only a component plan has
  (MERIDIAN-135). The `agent-call` and `owner` sort rules and the example of
  `review-executor.md` (v6), and rules 5 and 7 of `plan-fix.md` (v5), take their words from
  the plan's parent type; a component plan's text is the same as before.
- The integration plan's page shows a key flow and a component of the TDD by name, then its
  id small and muted (MERIDIAN-136), as the mockup does; an integration work order with no
  `depends_on` says "Depends on: nothing in this plan". The integration plan reply has a new
  `names` map (a key flow or a component id to its name).

## [0.5.0] - 2026-12-06

### Added
- The integration plan (MERIDIAN-131, MERIDIAN-118 part 2). A TDD gets a child document of type
  `integration-plan` (declaration v26, migration 0032): System Scenarios (`SYS-`, one for each
  key flow, run end to end), Integration Work Orders (`IWO-`, with `proof`, `waits` and
  `depends_on`) and an Integration Summary. On the Plans page, "Write the integration plan"
  is on when the TDD and every component plan are ratified, the TDD's decisions are recorded
  and no suggestion of the plan waits; a press asks in the page first.
  `POST /documents/{tdd_id}/integration-plan` makes the document and starts the plan run; the
  document page's "Write the plan" has the same start rule. New checks, all of which refuse
  Ratify (a save refuses only a new failure): I1 and I2 (`covers`), I4 `wait-unknown`,
  I5 `criterion-not-proven`, I6 `wait-misses-operation` and I7 `integration-work-order-cycle`;
  each failed check goes back to the agent in the repair loop. The review criteria are
  `end-to-end`, `waits`, `slice` and `no-design`. The run has no Clarifications section.
- The work queue puts the integration work orders in their waves after their waits (component
  "Integration plan"); a wait that is not in the queue is a new waiting reason,
  `wait-not-queued`. A missing or unratified integration plan is in "Not in the queue".
- The plan page shows "Waits for" by component and "proven elsewhere by <component>"; "Before
  the work can start" says the integration plan is not written or not ratified, and the Plans
  step is done only when it is ratified.
- The work queue (MERIDIAN-118 part 1). On the Plans page, "Build the work queue" puts the work
  orders of the ratified plans of a TDD in waves (code only, no agent budget), after an in-page
  confirmation that names the components not in the queue. Work orders that cannot start are in
  "Waiting" with their cause. The owner moves a work order one wave with "Earlier" / "Later";
  code refuses a move that breaks a need or puts two work orders that build the same module in
  one wave. "Rebuild the work queue" keeps valid moves and notes the ones that went back. The
  queue changes only on a build or a move; the page shows a notice when a plan, a low-level TDD
  or the TDD changed after the build. Migration 0031; `GET`/`POST /documents/{tdd_id}/queue`,
  `GET /documents/{tdd_id}/queue/preview` (the confirmation's counts) and
  `POST /documents/{tdd_id}/queue/move`.

## [0.4.0] - 2026-12-06

### Added
- Dependencies across components (plan.md §5.4). A TDD contract has `provider` (declaration
  v25), the component that provides it; an event is provided by its emitter. New checks, all
  of which refuse Ratify (a save refuses only a new failure): `provider-missing`,
  `provider-not-party`, `component-cycle` (TDD), `operation-not-built`, `flow-cycle`
  (low-level TDD) and `work-order-cycle-across` (plan). A TDD from before v25 gets none of
  them until its next save; its providers are inferred for the needs and the map.
- The needs of a plan are computed when read: `GET /documents/{id}` of a plan has `needs`,
  and `GET /documents/{tdd_id}/components` gives the components with their build steps, needs
  and cycles. A need blocks nothing.
- The plan page panel "What this plan needs from other components" and the row "Needs" on a
  work order.
- The Plans page of a project (`/projects/{id}/plans`): the dependency map in build steps,
  the cycle, "Before the work can start", the plans list, and a list on a phone. The project
  page links to it from the Plans step and the Plan column head, and a plan from its crumb.
- The Settings page (`/settings`, in the main menu): the owner edits `meridian.toml` in the
  portal: the switches under `[agents]`, the shared limits, the profiles, the type and verb
  profiles and limits, the sources and the scratch folder. A save writes the file (only the
  keys that changed) and the running service uses the new settings at once. A save after a
  hand edit of the file is refused (409); a value that the reader refuses is a 400 with its
  message. `GET /settings` and `PUT /settings` serve the page; the database settings never
  appear.
- `docs/meridian.example.toml` gives the verb `research-skip` limits: 300 seconds, 40 tool
  calls, 200,000 read characters.
- The rating and explain passes read a finding's `parent_item` on any ancestor (the parent, or
  a higher document), not on the parent only.
- A chosen option that breaks a requirement raises an item where it lives (research.md
  §18): when an answer chooses an option whose "Conflicts:" names ids, the answer run adds
  one blocking `conflict` finding on each id, in this document or the ancestor that holds
  it (any ancestor, not only the parent); with no known id, one item on the question. The
  note names the user who chose. The answer is never refused for it, and a second answer
  run adds no duplicate. The answer prompt (v8) writes such a choice and raises no item of
  its own for a conflict that the option names. A portal item that a grandchild raised
  shows its origin. Found in the live check of 2026-12-02: the prompt rule alone wrote
  a conflicting choice as a decision.
- Research skip modes (research.md §19): `[agents] research_skip` is `ask` (the default),
  `rule` or `assisted`. In `rule` and `assisted` a new PRD or TDD starts a check run (verb
  `research-skip`, migration 0030) that gives `research` or `skip` for each subject. `rule`
  then researches the `research` subjects and records the others as `skipped`. `assisted`
  shows the verdicts in a dialog on the document page; the owner changes the ticks and
  confirms (`POST /documents/{id}/research/choice`). The detail has `research_check` in
  `assisted` mode. A failed check leaves "Run the research" and "Skip the research".
- Each option of a design or low-level design question names what it breaks (research.md
  §17): a line "Conflicts:" with each requirement, decision or code rule, or "none found";
  code refuses an option with no such line. A prompt rule asks the answer run to check the
  owner's answer against the current code it changes, and to raise a blocking conflict
  instead of writing it; the live check of 2026-12-02 showed that the rule alone does not
  catch a chosen option's conflict, and §18 closes that case in code. An answer run's
  conflict finding is now blocking on every document type. Found in the PRD trial of
  2026-12-02.
- Research before a PRD's first draft (MERIDIAN-117, slice 4): `POST /documents` starts a
  research run (subjects `features`, `domain`, `pitfalls`, `existing`); the draft follows
  unless a blocking research question waits, and gets the claims in its prompt. The body
  takes `sources` and `skip_research` (the owner's reason). DEC-0025: a research run on a
  PRD gets tools. Declaration v24: the PRD review criterion `research`.
- The join session of a research run (research.md §14): after the subject sessions, one
  session finds the questions on one point and the uses that go against a recorded
  decision. Code makes one question item of each group (the questions' own texts, numbered)
  and drops such a use; no claim is merged. Found in the research trial of 2026-12-02.
- The options run of a TDD waits for its research (MERIDIAN-117, slice 3, first part): it is
  refused while the Research section is empty or a blocking research question is open.
  `POST /documents/{id}/research/skip` (the owner's reason) skips the subjects with no
  claim. The options, design and low-level design runs follow each claim's `use` and name
  the claims an item rests on; ratification is refused while an item rests on a claim
  that states no fact. Declaration v23: the TDD review criterion `research`. The portal
  gets "Run the research" and "Skip the research".
- The research run for a TDD (MERIDIAN-117, second part): `POST /documents/{id}/research`
  starts one run with one session for each subject (recorded decisions, libraries,
  architecture, pitfalls), all at the same time. Only a TDD for now. Each session has its own checks and one
  repair turn; code joins the claims that pass and stores them in the Research section as
  a revision by Meridian. A fact with no source becomes a question item. Describe starts
  after the run for the subject `existing`. New run verb `research` (agent type
  `researcher`), migration `0029-research-verb`, and the summary field `can_research`.
- DEC-0024: `[agents] web_lookups` is `true` by default. A research run, a design round and
  a TDD review search the web and open pages with no approval of each query; each query and
  URL is recorded with the run. A `meridian.toml` that sets `web_lookups = false` keeps the
  web off.
- The Research section of a PRD and a TDD (declaration v22; MERIDIAN-117, first part). One
  item is one claim: a subject, the fact, a status and its cite. Only Meridian's code fills
  the section, so a claim is in a document only when code checked its cite. No run fills
  it yet: the research run comes in the next part.
- The field `research` on a constraint or an assumption of a PRD, an option and a design
  decision of a TDD, and a design decision of a low-level TDD: the claims that the item
  rests on.
- The checks on the claims of a research session (`assistants/research.py`): a cited claim
  needs a page that the run opened and a quote that the page holds; a claim with no cite
  is refused; each subject needs a claim or one `nothing-found`.

### Changed
- `scenario-system-test` is exact: a caller of a contract calls its `provider`; the parties
  count only for a contract with no `provider`. It follows the direction rule of the
  dependencies: the handler of an event (its flow implements it) calls the emitter.
- The `RunCoordinator` owns every chain of runs and the swap of the runner. The next step
  reads the current runner; a run in progress finishes on its own runner. The runner has
  no chain function, and a test keeps it so (`docs/components/run-coordinator.md`).

### Fixed
- A document type that is not an abbreviation shows in lower case: "plan", no longer "PLAN"
  (`typeName`).
- The service's messages name a type as the portal does: "The low-level TDD changed", no
  longer "The LOW-LEVEL-TDD changed" (`type_name`).
- The cycle search of the dependency checks stays inside a strongly connected component, so
  a large plan graph with few cycles no longer takes seconds at each save.
- An agent's first draft or change list (`submit_draft`, `submit_changes`) that closes a
  cycle across components is refused, as a save is.
- A plan run's repair turn names a `work-order-cycle-across` once.
- On the Plans page, a "no flow builds" problem starts with the component's name. A plan's
  needs are in the order of the TDD's components. On a phone, the plan panel keeps the label
  of each column, and the short end of a work-order range ("04") has its full id as its
  accessible name.
- A research session no longer asks the owner about gaps in its own reading (a page that
  gave an error, so it read another copy): it writes them in `gaps`, which the run record
  keeps. A fact that the document needs and that has no source is still a question
  (research-only check of 2026-12-02).
- Item ids no longer repeat after item 99 of an `NN` pattern (or 999 of `NNN`): an id
  pattern matches its width or more digits, as the ids that Meridian writes have them.
  Before, every new item after 99 got the same id (MERIDIAN-124).
- An open advisory question on the Research section's header no longer holds the design
  rounds of a TDD, and a round does not list it: it waits for the owner as each advisory
  does (research trial of 2026-12-02).
- A document that was drafted under an older declaration can be ratified when the newer
  declaration adds a section that stays empty. Before, the ratification failed with "section
  … has no header block id". Each stored revision now has a header for each section.

## [0.3.0] - 2026-12-01

Versions of this release: `meridian-core` 0.3.0, `meridian-cli` 0.3.0, `meridian-web` 0.3.0,
`meridian-api` 0.2.0; `meridian-ui` stays 0.1.0. This is the first version heading of this
file: each entry below it was made before this release.

### Added
- The rest of the agent limits (MERIDIAN-25, third part), each for all agents (`[agents]`),
  for an agent type or for one verb. As shipped, none of them limits a run.
  - `prompt_chars` and `read_chars` for a type and a verb. Before, they were one value for
    all runs. A session verb (`rate`, `explain`, `complete`, `owner_brief`, `executor`) now
    takes the limits of its agent type.
  - `allowed_tools`: the tools that a session can have. A run that needs a tool that is not
    allowed stops before a session opens, with a reason that names the tool. A design round
    whose verb does not allow `web_search` runs with no web.
  - `[….tools.<tool>]`: `max_calls`, `result_chars` and `timeout_seconds` of one tool. The
    two web tools take no such table.
  - `input_tokens` and `output_tokens`: soft caps on the tokens of one run, checked after
    each turn. A good turn that passes a cap is kept; no more turn is sent after it.
  - `docs/meridian.example.toml` shows each of them, with each tool by name.

### Changed
- A session verb (`rate`, `explain`, `complete`, `owner_brief`, `executor`) now takes the
  limits of `[agents]` and of its agent type. Before, its sessions always had 60 tool calls.
  Example: `[agents.types.reviewer] tool_calls = 20` now also holds each `executor` and
  `complete` session to 20.
- The thinking depth of a model in the configuration (MERIDIAN-25): a profile takes
  `effort` (`low`, `medium`, `high`, `xhigh`, `max`), which goes to Claude and Codex. A
  `langchain` profile with `effort` stops the start. Tradewind is now v0.17.0: v0.16.2
  passed the value to Codex only and refused `max`.
- `docs/meridian.example.toml`: an example of the configuration file with each possible
  setting. A test loads it with the real reader and checks that it names each verb, each
  agent type, each limit, each backend and each thinking depth.
- README: the section "Configuration".
- The plan page reads as a plan (owner review of the page, 2026-12-01). Plan Summary and
  Work Orders are open; a work order has its title as heading, its fields in the design
  order with no empty field, and each id as a link. "Decisions to check" shows the plan's
  own decisions (the clarifications). Each coverage list is a folded line with a count.
  The first blocking question is open, with its proposed call, where the answer is kept,
  the reply, and the explanation folded. "Go to" links lead to the parts of the page. On
  the real trial plan, the page went from 65,120 to 21,439 pixels.
- The choices of a reply box end with "Other:" and a text box, which is enabled only while
  "Other:" is selected. A choice that only means "another answer" is not shown, and one
  proposed call is a choice (`explain.md` version 4).
- The list "The agent's calls" of a plan shows one check box for each call, none selected,
  with "Select all" and "Clear". "Keep the selected calls" keeps only the ticked calls
  (`POST /items/{id}/accept` takes `calls`).
- The project map shows the plan stage and the plan of each component.
- The calls of the coding agent in a plan review are one list, and a repeated question is
  not raised again (MERIDIAN-121). The review puts all `agent-call` entries on one item
  "The agent's calls". When the owner accepts it, code writes each call as a clarification
  of the plan (source `call`) and names it in `keeps` of its work order. The new pile
  `asked` is for a question that an item of the plan asks already. `review-executor.md` is
  version 3.
- Agent types in the configuration (MERIDIAN-25, first part). Each verb belongs to one of
  six types (`drafter`, `designer`, `editor`, `reviewer`, `recorder`, `researcher`).
  `[agents.types.<type>]` sets the profile (the model) and the limits `time_cap_seconds`,
  `tool_calls` and `max_attempts` of all verbs of the type. A verb entry wins over its
  type. Not built yet: token caps, limits for each tool, the list of allowed tools, and
  `prompt_chars` and `read_chars` for each type.
- The reply box of an item shows the answers that the item offers as radio buttons, with "Other" and a text box last
  (`docs/components/readable-items.md` §3.5). The explain session lists the choices
  (`explain.md` version 3; `ExplanationOut.choices`).
- Each document page has the link "Export as Markdown": the latest revision as a `.md` file.
- The executor pass of a plan asks the owner about a gap
  (`docs/components/plan-clarifications.md` §8). In the review of a plan, the pile `owner`
  raises a blocking question item on the work order, with the proposed call and the home
  of the answer. Before, the gap was a blocking finding on the low-level TDD, which opened
  the design again. The pile `parent` is now only for a fault of the design. The fix loop
  does not take a question. `review-executor.md` is version 2.
- A plan run can ask (declaration v21; `docs/components/plan-clarifications.md` §8). One
  run asks or writes. An ask run raises question items on the plan, each with the home of
  its answer (`Home: design` or `Home: plan`), and the list "The agent's calls". The plan
  run does not start again while a question is open. The write run records each answer and
  each kept call as a clarification of the plan (field `home`), and a work order names them
  in `keeps`. When the owner ratifies the plan, Meridian copies each clarification with the
  home `design` into the low-level TDD as an amendment: the low-level TDD stays ratified.
  New checks: `plan-home`, `plan-clarification-missing`. Code drops the suggestion of an
  output that asks. `plan.md` is version 4.
- Clarifications (declaration v20; `docs/components/plan-clarifications.md`, owner decision
  2026-12-01). A low-level TDD and a plan have a list section Clarifications: one entry has
  the item that it is about, the question, the answer and its source (`owner`, `call`,
  `fact`). A work order names the entries that it must keep (`follows` for the design,
  `keeps` for the plan). The amendment rule: when the owner accepts a suggestion that only
  adds clarifications to a ratified low-level TDD, the design stays ratified (a new
  ratification of that revision, by that owner). Each other save sends it to draft, as
  before. The plan run does not write clarifications yet.
- The executor pass of a plan (`docs/components/plan.md` §5.3). Before a review of a plan that
  the owner starts, a `builder` run opens one session for each work order, all at the same
  time. Each session reads its work order as the coding agent that must build it (the work
  order, the plan summary, what the work orders before it built, and the design with the
  named items in full) and lists each question that it would have to guess. The review sorts
  each question, and code checks the sort: `answered` with a quote (no item), `agent-call`
  (an advisory item on the work order), or the new pile `parent` (a blocking finding on the
  named item of the low-level TDD, which holds the plan). A session that fails does not stop
  the review. Prompts `executor-system.md`, `executor.md`, `review-executor.md`.
- The size of one work order has a limit (declaration v19; owner decision 2026-12-01). One
  work order builds at most 3 modules of Internal Structure, or its goal says why it cannot be
  smaller. The plan prompt (`plan.md` version 3) and the fix prompt have the rule, and the new
  review criterion `size` checks it as a blocking question. The number of work orders in a
  plan has no limit.

### Changed
- An unknown key in `[agents]` or in a profile stops the start (for example `efort` or
  `explain_pas`). Before, such a key loaded with no message and had no effect. A
  configuration file with a stray key there must remove it.
- A component design can say that an acceptance criterion is proven elsewhere (v18; second
  plan trial run, MERIDIAN-115). Several components realize one FR together, so the rule "each
  criterion of a realized FR has a scenario in this design" refused a design whose system
  tests had moved out. Design Summary has `proven_elsewhere`: entries with the criterion and
  the reason. Such a criterion needs no scenario in this design (the new field attribute
  `covers_except`). The second design phase can write Design Summary for this. The review
  criterion `alone` asks if each reason is true. `low-level-design.md` is version 30.

### Changed
- A work order names what it builds by id (declaration v18; from the first plan trial,
  MERIDIAN-115). A module of Internal Structure and an entity of the Data Model of a low-level
  TDD have ids (`MOD-{prefix}-NN`, `ENT-{prefix}-NN`). `builds` of a work order names them, and
  each one must be in a work order. A new field, `follows`, names the Design Decisions that a
  work order must keep. The field `area` and its two checks (`work-order-area-unknown`,
  `work-order-module-unused`) are removed. An item that was saved before v18 gets its id at
  the next save of its document (`with_item_ids`). `plan.md` is version 2.
- A scenario of a component design needs only what its component calls (v18; MERIDIAN-118). A
  scenario has the field `needs`, the other components that must run for it. Code refuses a
  scenario that needs a component which this component does not call
  (`scenario-system-test`): it is a system test, and no work order of the component can prove
  it. The design run keeps the part that the component proves alone and raises the system
  test on the key flow of the TDD. The low-level review has the criterion `alone`.
  `low-level-design.md` is version 29.

### Added
- The review-fix loop of a plan (`docs/components/plan.md` §5.5; owner rulings 2026-12-01,
  after GSD's revision loop and superpowers' fix loop). After a review of a plan raises a
  blocking finding, a fix run (the new verb `plan-fix`, prompt `plan-fix.md`) makes the
  smallest change that removes the findings. Meridian applies its suggestion with no Accept by
  the owner (`AuthoringService.apply_fix`; an exception to DEC-0020 for this run only), and a
  review reads the plan again. The loop stops when no blocking finding is open, after 3 fix
  rounds, when the count of findings does not go down, or when a fix run changes nothing; the
  last run says why in its result line. Then the owner reads and ratifies. The loop is its own
  module (`assistants/fix_loop.py`): it names no verb and no document type, and each step is
  one method, so another document type or another order can use the same parts. Migration
  `0028-plan-fix-verb`; `plan-fix` is a verb of `[agents.verbs]`; a run has `fix_loop_pending`.

### Fixed
- "Draft details" showed on each work order of a plan. The run drafts the requirements of
  an FRD feature, so the button and the run are now only for the features of an FRD.
- The export of a document copied the whole Markdown into the page on each render. It is
  made at the click now.
- An item id is never given to a second item (MERIDIAN-116). The number of a new item counted
  on from the highest id of the latest revision only, so the id of a deleted last item was
  given to the next new item. Example: `WO-PRI4-05` is deleted, and the next new work order
  was `WO-PRI4-05` again. Now the count reads the ids of every revision of the document
  (`MeridianStore.used_item_ids`), and a deleted item leaves a gap. The rule is from the
  comparison with other planning systems (`docs/research/plan-formats.md` §8).

### Changed
- The low-level design covers the cases that no requirement names (owner decision 2026-12-01;
  from superpowers' "Review Focus", `docs/research/plan-formats.md` §8). The design 1 phase
  writes an Error Handling item and a flow ending for at most five probable inputs or
  conditions that no FR names and whose wrong result does harm (an empty input, a very large
  input, two requests at the same time); design 2 writes their scenarios. The review of a
  low-level TDD has a new criterion, `unmet` (v17): it raises such a case only when the
  document gives no result for it, and raises nothing when no case passes that test.
  `low-level-design.md` is version 28.
- The RUNBOOK says how to get a review by a different model from the writer's: the `review`
  verb gets its own profile. No code change.

### Added
- The plan run (`docs/components/plan.md` §4): on a plan with no work order, **Write the
  plan** starts a run of the new verb `plan` (`POST /documents/{id}/plan`; the document read
  gives `can_plan`). One agent reads the ratified low-level TDD and writes the Plan Summary
  and every work order as one suggestion (prompt `plan.md`, with the list of the code checks
  that the declaration generates). Code refuses, in the same repair turn: more than one
  suggestion (`plan-one`), an empty output (`plan-empty`), an item on the plan itself
  (`plan-asks`; a missing fact is a finding on the low-level TDD), a change outside the Plan
  Summary and the Work Orders (`plan-scope`), and a coverage gap that a save does not read (a
  flow or a scenario in no work order). Migration `0027-plan-verb`; `plan` is a verb of
  `[agents.verbs]`.
- The plan prompt and the plan review take rules from the planner and plan-check prompts of
  GSD, superpowers, gstack, Compound Engineering and Spec Kit (owner ruling 2026-12-01; the
  comparison is `docs/research/plan-formats.md` §8): no reduced item, a size test in the two
  directions, a goal as a result. v17 has a fifth plan criterion, `full`.
- The plan, the child of a low-level TDD (`docs/components/plan.md`; owner decision 2026-12-01).
  Declaration v17 adds the type `plan` with a Plan Summary and a list of work orders
  (`WO-{prefix}-NN`: `title`, `goal`, `builds`, `proof`, `no_proof`, `depends_on`, `area`), and
  its four review criteria. A ratified low-level TDD can start its plan; no agent run writes a
  plan yet. Code checks each work order (`application/docmodel/work_orders.py`): it has a proof
  or a reason for none, not both (`work-order-proof`); no work order depends on itself through
  others (`work-order-cycle`); each `area` is a module of the low-level TDD
  (`work-order-area-unknown`) and, at Ratify, each module is in an `area`
  (`work-order-module-unused`); each scenario in `proof` can pass, because the work order or one
  that it depends on builds what the scenario tests (`work-order-proof-unbuilt`). The
  declaration's own rules check that each flow, contract detail, delta item and scenario of the
  low-level TDD is in a work order. Migration `0026-plan` lets a document have the type `plan`.
- A delta item of a low-level TDD can have the kind `data` (a table, a column, a file format) or
  `configuration` (a key, its type, its default), so a plan cannot leave out a thing that the
  design adds (v17).

### Changed
- Meridian's web app starts from projects (`apps/meridian-web`; owner decision 2026-11-30). The
  landing page has four entries: Projects, Systems, Decisions, Entities. The projects list shows
  each project with a line of its seven stages (brief, PRD, FRD, TDD, low-level TDDs, plans, work
  orders) and what waits on the owner. A project page is a map: the chain from the product brief
  to the TDD, then one row for each component of the TDD with its low-level TDD. A project is a
  root PRD and the documents under it; Meridian has no project record yet. Plans, work orders,
  Systems, Decisions and Entities say "not built yet". Each page has a header with the four
  parts, and a document page links back to its project. The new-PRD form is now the new-project
  form at `/projects/new`. No server change.
- An open item has one **Send** button under its reply (`apps/meridian-web`, version 0.2.0), in
  place of **Send reply** and **Answer and suggest the edit**: the two labels were too close in
  meaning. A check box, **Suggest edit from this answer**, is on by default; with it, Send also
  starts the agent's run that suggests the edit. The reply box is a text area.
- The portal has a reading layout (MERIDIAN-110; `apps/meridian-web/src/app/globals.css`, its
  first stylesheet): a text column of about 75 characters in place of the full window width, a
  sans-serif face with more line space, a rule and space above each main part, and styled
  tables, folds, buttons and inputs. A block of a section shows its item id and then one line
  for each field with its name, in place of one run of text with `;` between the fields. The
  block or section that a link opens shows a tint that fades, so the reader sees where the jump
  ended. No change to the content or to what a control does.
- The four verb classes of the agent runner are objects that the runner holds (`_ReviewRuns`,
  `_ReviseRuns`, `_ConsistencyRuns`, `_ShortRuns`; MERIDIAN-114). Each gets what it reads when it
  is made and builds its own verbs. `DraftRunner` has no base class, so the deviation from
  GUIDELINES §8 in `docs/ARCHITECTURE.md` is closed. `DraftRunner.run_review`, `run_revise` and
  the other `run_*` names work as before. No change in what a run does.
- The shared session code of the agent runner is an object that the runner holds (`_Sessions` in
  `sessions.py`; MERIDIAN-114): the repair loop (`attempts`), the failure of a run (`fail`), the
  typed verbs and the shared prompt parts. The verb classes call it as `self._sessions`. The
  background tasks (`_schedule`, `wait_idle`) are the runner's own. No change in what a run does.
- The revise run, the consistency run and the short verbs (PRD draft, extract, decisions, lookup)
  have their own modules: `revise.py`, `consistency.py` and `verbs.py` (MERIDIAN-114). `runner.py`
  keeps the builder run, every `start_*` and the chain between runs (2,907 lines to about 900).
  The code only moved; a log line has the logger name of the module that writes it.
- The side passes of the agent runner are an object that the runner holds (`_Passes` in
  `passes.py`; MERIDIAN-114), not a class of its chain: it has its own state, builds its own four
  verbs and runs its own side session. No change in what a pass does.
- `runner.py` is split into a chain of four modules (MERIDIAN-114): `sessions.py` (the repair loop
  and what every verb shares), `passes.py` (the rating, completeness, explain and owner brief
  passes), `review.py` (the review run and its tasks) and `runner.py` (the other verbs, every
  `start_*` and the chain between runs). `DraftRunner` and its methods are as before. The code
  only moved. A log line now has the logger name of the module that writes it:
  `meridian.application.assistants.sessions` (the repair loop and the end of a run),
  `...assistants.passes` (the side passes) or `...assistants.review` (the review tasks); before,
  each had `...assistants.runner`.
- A review run's submit is a list of tasks (`_REVIEW_TASKS` in `review.py`; MERIDIAN-114): the
  quote rule, the landed findings, the coherence answers, the builder sort, the tool-limit
  finding, the claims, the completeness pass, the rating pass, the explain session and the owner
  brief. Each task has up to four steps (check, before the store, stored, after). No change in
  what a review does.
- The owner brief is on by default (`[agents] owner_brief_pass = true`): the owner's reading test
  passed on trial 7's Meridian web low-level TDD (16,529 words; brief 1,058 words).
- An answer run no longer returns an empty output: when it judges that the document already says
  the answer, it raises a `conflict` finding that quotes the block and the reply. A related rule
  does not count. Trial 7: 10 of 44 answer runs changed nothing; on a copy, 3 of 12 runs before,
  0 of 12 after (every run made the change).
- A design round (TDD and low-level TDD) asks the class before the case (low-level-tdd step 5,
  tdd-decide-first §2.3): one rule for a kind of case, then each case it settles is a call.
  Measured on trial 7's Converter adapter (3 runs per arm): 9.7 questions on average before, 5.7
  after; follow-on cases about 4.3 before, 1 after.
- A routed item keeps the review's rating (owner ruling 2026-11-29, design-evidence §2.1). The
  code no longer makes a routed item `blocking` because a child cites its parent item, at raise
  time or when a child's save cites it. In trial 7 that rule made almost every routed item
  blocking, also when the review's own text said "the rating is advisory".
- The consistency pass runs before a later review of a TDD too, not only of a low-level TDD
  (MERIDIAN-109, consistency-pass §8). Trial 7: the TDD had about nine re-checks in one day and
  no pass; the low-level TDDs with the pass settled fastest.

### Added
- `docs/components/plan.md`: the design of the plan stage, first slice (not built): the `plan`
  document type with work orders as its items, the plan run's prompt rules, the checks by code
  (coverage, dependency cycles, and that a work order's proof can pass when it is done), the
  review criteria, and the executor pass.
- `README.md`: what Meridian is, its status, the repository layout, the requirements, a quick
  start, the development rules and a map of the documents.
- `docs/research/plan-formats.md`: how other plan-driven coding-agent systems build a plan, a
  proposal for Meridian's plan stage, and the owner's decisions (a work order is an item of the
  plan; one work order is one pull request; a plan holds modules and no code).
- The owner brief (MERIDIAN-89, `docs/components/owner-brief.md`): with
  `[agents] owner_brief_pass = true` (on by default, see Changed), a review of a TDD or a low-level TDD
  opens an `owner_brief` session (`[agents.verbs] owner_brief = "<profile>"`) after it stores
  its items, at the same time as the explain session. The session writes a five-part brief of
  the reviewed revision (what this is, how it works, the decisions that matter, the risks, what
  is not built), each statement with the blocks it cites. Code drops a citation that is not a
  block of the document or of an ancestor, a statement with no citation left, and a decision
  whose id is not a Design Decision of the document or of its `follows`; a count over its limit,
  an item id in a text or a control character gets one repair turn. Code resolves each citation
  to its document and section and stores the brief in the new `revision.owner_brief` column
  (migration 0024). `DocumentDetail.owner_brief` carries the newest one with its
  `revision_seq`, and `RunOut.owner_brief_pending` keeps the page polling. The page shows the
  brief above "What needs you", with links to the cited blocks, and says when it is from an
  older revision or a new one is being written. `usage["owner_brief"]` records the pass; a
  failure never fails the review.
- "Waiting on you" opens each item in place (owner-brief §3.6): its full note, its explanation
  and the reply and accept controls, one component that the Items list uses too.
- A low-level run's `read_items` also reads each ratified sibling low-level TDD, read only, and
  its description lists each sibling with its contract details and their operations
  (MERIDIAN-107, low-level-tdd step 5). A caller can then use the builder's exact names. A
  draft sibling is not read.
- The completeness pass (MERIDIAN-91, `docs/components/completeness-pass.md`): with
  `[agents] completeness_pass = true` (default `false`), a full review of a low-level TDD opens
  a `complete` session (`[agents.verbs] complete = "<profile>"`; use an Opus profile) after its
  output passes the checks. The session runs four checks (endings, names, inputs and outputs,
  errors) over the whole document and gives the gaps where the document is silent. Each gap
  becomes a `missing` finding of the same review, after the review's own items: rated, stored
  and explained like them. A gap passes the review's quote rule and the item checks of
  `apply_review` (one shared helper, `review_item_findings`); a gap that still fails after one
  repair turn is dropped alone. `usage["complete"]` records the pass; a failure never fails the
  review, and a repeated attempt does not run it again.
- Low-level flows (MERIDIAN-94, `docs/components/low-level-flows.md`): declaration v16 adds
  the low-level TDD section Flows (`LF-{prefix}-NN`: `name`, `refines`, `implements`, `inputs`,
  `steps` and `endings` records) and the Error Handling field `outside_flows`. Design 1 writes
  Flows. Save checks: `flow-release-missing`, `flow-error-ending`, `flow-value-unknown`,
  `flow-step-after`. Ratify and design-1 checks: `flow-error-unhandled`,
  `flow-implements-unknown`. A flow joins the coherence group of the contract detail of its
  operation and of each error it handles. The page draws each flow as a Mermaid sequence
  diagram (new web dependency `mermaid` 12.3.0, loaded lazily), above its record tables.
- Readable review items (MERIDIAN-91, `docs/components/readable-items.md`): with
  `[agents] explain_pass = true` (default `false`), a review that stored its items opens an
  `explain` session (`[agents.verbs] explain = "<profile>"`) that writes, for each finding,
  a background, the item in plain words, the documents' exact quotes with their ids, and what
  goes wrong if it stays. Code checks the quotes (a quote in no text is dropped with a note, a
  wrong id is not shown) and stores the parts in the new `thread.explanation` column
  (migration 0023). `ItemOut.explanation` carries them and the page shows them under the
  note. `usage["explain"]` records the pass; a failure never fails the review.
- The rating pass (MERIDIAN-91, `docs/components/rating-pass.md`): with
  `[agents] rating_pass = true` (default `false`), a review's checked findings go to a second
  session with the verb `rate` (`[agents.verbs] rate = "<profile>"`; use an Opus profile),
  which rates each one by the blocking test. Meridian stores the rater's rating, ends a changed
  note with "(Rating pass: <why>)" and records `usage["rating"]`. The builder sort's `owner`
  items, `(quote not found)` and `goals-fit` findings and code findings are not rated. When the
  rater fails, the review keeps its own ratings.
- Review severity (MERIDIAN-91, `docs/components/review-severity.md`): the review prompt now
  rates a finding by the blocking test on both sides (a probable scenario that builds the wrong
  thing is blocking), says when a `conflict` is blocking, and the builder sort sends a question
  about another component's interface, a failure path or a conflict to `owner` (blocking). An
  `owner` entry may carry a proposed call.
- **What needs you** (`docs/components/what-needs-you.md`, built; MERIDIAN-93): a view at the
  top of the document page. "Waiting on you" lists the open items that gate Ratify, then the
  open questions, each linked to the Items list. "Decisions to check" lists each decided
  Design Decision with its origin (never asked first, then the agent's calls with who kept
  them, then answers with who answered), and for a low-level TDD the TDD's decisions it
  cites. The sections under "Saved revision" fold, with item counts; the open ones are kept
  for each tab. `ItemOut` gains `gates`, `reply_authors` and `created_at`.
- Each agent run records its failed attempts in `usage["attempt_log"]`: the attempt number,
  the outcome (`checks-failed` with its findings, or `no-output` with the reason), at most
  20 findings for each attempt, each message cut to 300 characters. A failed run, or one that
  a repair turn saved, can now be read after its session transcript is deleted.
- "Reject: the parent is right, fix the child" on an item that a child raised on its parent
  (`POST /items/{id}/reject` with `fix_in_child`): the item is rejected on the parent and the
  same finding is raised on the child as a blocking conflict, at the place the child recorded
  when it routed the item. Before, rejecting such an item lost the child's defect.
- The consistency pass also reads the parent's changes (MERIDIAN-90, consistency-pass §7): at
  a low-level TDD's Review, the TDD's blocks changed since the child was last checked against
  it (from the `parent_revision` the last pass recorded, else the revision the child's
  ratification pins) go into the pass, and a parent change alone makes the pass due. The pass
  names only the child's blocks. A draft parent adds nothing.
- **The consistency pass** (`docs/components/consistency-pass.md`, built; low-level TDD only):
  - Before a low-level review, one run finds blocks that state a changed fact with the old
    text. If it finds none, the review starts. If it finds some, a fix run replaces only the
    named blocks (`consistency-outside`, `consistency-item`, `consistency-one-suggestion`).
  - The review starts when the owner accepts the fix.
  - A failed pass never blocks the review.
  - `[agents] consistency_pass` (default `true`) turns the pass on or off.
  - Migration 0022.
- **The design review loop** (`docs/components/design-review-loop.md`, built):
  - Runs see slices: code builds a ref graph and gives each run the blocks it needs in full
    text and the rest as one line each; `read_items` reads a block by id; the prompt and the
    reads are cut to `[agents] prompt_chars` and `read_chars`.
  - Every agent limit is in the config file: `[agents]` `time_cap_seconds` (1800),
    `tool_calls`, `max_attempts`, `prompt_chars`, `read_chars`, and per verb under
    `[agents.verbs.<verb>]`. Each is a positive integer or `"none"`. Every run has the time
    cap, also a run with no tools.
  - TDD Details run twice (`design-details-1`, `design-details-2`); Key Flows and Contracts
    moved to the design run.
  - Contracts and flows are structured (declaration v15): `parties` refs, nested
    `operations` records, flows that name `<CON>.<op>`. Code checks the refs, that each
    operation is used, and that a writer is a party. An agent suggestion that drops a record
    must list its key in `remove`.
  - Coherence groups: each writing run answers a check for each group that holds a changed
    block (`coherence-unanswered`, `coherence-conflict`); the calls-list round checks the
    group of all Design Decisions.
  - Full review and narrow re-check, with the **Full review** button; a narrow re-check
    checks that each accepted fix landed.
  - The builder pass before the first review of a low-level TDD (`builder-unsorted`,
    `builder-quote`).
  - Claims, cites and quotes: required cites on contracts (`evidence-required`), the claim
    list of a review (code attaches the marker of a true claim; `claim-*` codes), and the quote
    rule (a finding with no valid quote is advisory; a routed one is a repair,
    `review-quote-missing`).
  - Design 2 checks (`low-level-design-2-missing`, `low-level-design-2-scenario`).
  - Ratify is not finished until the decisions are recorded; the decisions field `reasoning`
    is now `rationale`.
  - Migrations 0018 to 0021.

### Changed
- Tradewind v0.16.2 (was v0.16.1): `claude-agent-sdk` 0.2.189, which bundles Claude Code 2.1.332.
  A profile on `claude-opus-5-5` (for example for the `rate` or `explain` session) now runs;
  before, Claude Code 2.1.258 refused that model.
- A review raises a conflict with the parent on the child when the child is wrong, with the
  parent's words in `quote_other`; `parent_item` is only for a parent that is wrong. A
  low-level design phase changes its own text to follow the TDD instead of raising a TDD
  defect.
- A parent re-Ratify checks a child that was never ratified, and a child edited after its
  ratification.
- A writing run gets the findings of every check, the save checks included, in one repair
  turn. Before, a design phase got one check per turn and could use all its turns.

### Fixed
- Audit fixes (2026-11-30): a newline inside a list entry or shape value is now the
  finding `field-newline`, so a save cannot silently split or wedge the item in the web's
  line-based edit boxes; a non-string `covers` tag value is a `field-type` finding, not a
  crash; `describe_checks` states the cross-document stem rule and the one-line rules;
  door findings on saves, accepts and add-item are differenced against the base, so a
  normalization-rule change cannot wedge the operator's work on blocks nobody touched (an
  agent round still repairs its own in the loop); threads raised in one write keep their
  order (migration `0025-thread-order`); `meridian serve --host localhost` (and `::1`)
  keeps the loopback Host allowlist; the document page's suggestion Accept/Reject disable
  while a block edit is open. Removed the unused `GET /runs/{run_id}` endpoint (the
  document detail carries the run).
- The `review-anchor-unresolved` message names what is wrong: "<section> is not a section of
  this document", "<section> holds no items; give item null to anchor on it", or "<section>
  has no item <item>". Before, every case gave "a review item anchors to a declared section and
  item", which a repair turn could not act on.
- An open advisory item that a child raised on its parent no longer refuses the child's
  Ratify; only a blocking one does (owner ruling 2026-11-27).
- The decisions run is no longer refused by the API (`reasoning_extraction`, MERIDIAN-86):
  an array of objects in the output caused the refusal (a controlled test: 11 of 15 runs
  refused, against 0 of 15 with one text field). The output is now one text field of
  labelled records (`RECORD:`, `SCENARIO:`, `DECISION:`, `RATIONALE:`, `ALTERNATIVE:` with
  `REJECTED BECAUSE:`, `CONSEQUENCES:`); code parses it, and a record with a missing or
  repeated label is a `decisions-format` finding for the repair turn. A record keeps
  `scenario` (the situation the decision applies to). After a turn that loses its session
  (an API refusal), the next attempt runs in a new session.
- The lane check of a low-level round no longer refuses the conflict question that code
  writes from the model's note.
- A builder question that names an item id goes on that item, not to Open Questions.
- The document page keeps polling between the builder run and its review.
- Every agent run that has a time cap has 1800 seconds (owner ruling). Before, describe, review and
  decisions runs had 600 seconds. The per-verb cap table is gone.
- The TDD design run and the TDD details run have a 1800-second time cap, as the low-level
  design run. Before, they had 600 seconds and failed in live trials, as the design run now
  writes the whole design in one run and the details run writes the cross-cutting concerns
  and the Architecture Delta over a large design.
- The TDD design rounds end by code, as on a low-level TDD. Before, the model ended the
  rounds and wrote the design when it judged the frontier empty. Now the phase comes from
  the document: rounds while a question is open or the owner has not accepted the item
  "The agent's calls" (`design-round-scope`: Design Decisions and Open Questions only);
  then one design run that writes Design Summary and New & Changed Components
  (`design-missing`) and raises no item except a defect of the FRD with `parent_item`
  (`design-scope`). The code marks the calls item, so only the owner closes it.
- Accept closes an answered question (owner ruling B). Before, Accept on a question gave
  HTTP 400, so an answered question stayed open and the run stayed in rounds. Accept on a
  question needs an owner reply; code reads the item state.
  A design run (both TDD levels) must write a decided Design Decision for each accepted
  question (its rationale starts with the item ref), or the save check refuses it. An item
  now has `owner_replied`.
- A design phase writes its sections and asks nothing. Design 1 and design 2 must make one
  suggestion and fill their required sections (`low-level-design-1-missing`,
  `low-level-design-2-missing`); the TDD phase also makes one suggestion. A design phase
  raises only items with `parent_item`; every local item is refused. NFR Conformance is
  required only when a TDD item names the component, and `realizes` only when the TDD
  component has it.
- A Design Decision for an accepted question starts its rationale with the first 8
  characters of the question's ref; a design run writes one for each accepted question
  that has none.
- An old-form or unparseable cite is a blocking finding raised by code (`evidence-form`),
  once for each cite. Before, it was left out.
- A low-level TDD has its own id prefix: the parent prefix plus the component number
  (`COMP-PRI-04` gives `PRI4`), so its ids no longer repeat the TDD's.
- A low-level round question that names another component as its source is refused
  (`low-level-round-lane`); the prompt asks only questions that change what the component
  builds. A choice that a TDD leaves to a low-level design names its owner component.
- A design round with no suggestion, item, close or reply now fails its checks, so the
  repair loop asks again (drive 2 had one empty round). A review run whose document read
  fails is now marked failed, not left running.

### Added
- **The design in two phases.** After the rounds, `low-level-design` runs design 1 and then
  design 2. The code chooses the phase from the document state. Rounds run while a question
  is open or the calls are not kept. The calls are kept only when the owner presses
  **Accept** on the item "The agent's calls"; a reply alone keeps the rounds, and the next
  round asks the calls that the reply names. The code marks that item (class
  `agent-calls`) when a round raises it, and no run can close it. The design phases ask no question; a new choice that the design needs is a
  decided Design Decision with its reason (design 2 may now write Design Decisions). `covers_from`
  coverage is a Ratify check, not a save check. A retry after a lost turn resends the first
  prompt. Each failed turn logs a WARNING. A Binnacle cite is `binnacle:<source>:<id>`, for example `binnacle:meridian:DEC-0016`.
- **A child's finding on its parent goes to the parent.** A review item may name a parent
  item (`parent_item`, in the schema of each type with a parent). Meridian raises it on the
  parent, anchored on that item, with the child as its origin (migration 0015 adds
  `thread.origin_document_id`); nothing is raised on the child. It keeps the review's
  rating (owner ruling 2026-11-29); a routed blocking item cannot be deferred. The child's Ratify waits for the blocking ones: "The TDD has N open items from this
  document". When
  the parent item is deleted, the item moves to its section header, its text starts with
  "<id> (now removed)", and it stays open. The low-level rounds check the TDD first, and the low-level
  rounds and review get the open routed items; the page shows "From the low-level TDD of
  <title>".
- **The `verified` review and the evidence record.** Declaration v15 adds the criterion
  `verified` to `tdd` and `low-level-tdd`. Each cite is verified once: the review reads
  every cite that no earlier review found true, and such a cite again only when its place
  changed since the commit where a review last found it true (the old side of
  `git diff -U0` for a line range, carried to that commit; the blob for a whole file); the
  code records the others `current`. A Binnacle cite goes to the review with its record
  text. The review answers each listed
  cite in `evidence_checks` with `verified` or `finding` (a finding cites it in its note); a
  changed place found true is recorded `changed-true`. A cite that the code cannot check
  becomes a blocking finding. Migration 0016 adds the table
  `evidence_check` (one row per marker per review run); the document read gives
  `evidence_summary` and the page shows one line. The read tools take an optional `commit`
  on the source's remote, so a run can read the cited version. Migration 0017 adds
  `evidence_check.block_hash`: a verified cite is skipped only while the text of its
  statement is the same, so a rewritten claim that keeps its cite is read again. A cite with
  an open finding item is not read again and gets no second item; its row links to that item.
  A review's new items come back in the order given, so each evidence row links to its own
  item.
- **Two ratings.** `major` is removed: an item is `blocking` or `advisory`, by one test
  question ("If this item stays as it is, would someone who builds from this document build
  the wrong thing, or be unable to build it?"). Declaration v15 and the prompts say it;
  migration 0014 turns each stored `major` thread into `blocking`; the gate reads "N blocking
  items open". Declarations v1-v14 keep `major`; a `major` raised under them is stored
  `blocking`.
- **Low-level TDD slice 3: decide first, plannable.** Declaration v15: the required section
  Integration Scenarios (kind positive, negative or boundary; given, input, expected;
  `requirements`, `contracts`, `errors`, `nfrs`; the Field key `covers_from` sets the
  coverage against Design Summary `realizes`), `verification` on NFR Conformance, the item
  ids CD, EH, NC and IS, and the review criteria `plannable`, `fits`, `failure` and
  `meets`. `low-level-design` runs as rounds on the design round path: at most one
  suggestion; a round that asks changes only Design Decisions and Open Questions; an empty
  round fails; "Draft the design" is refused once Design Summary has an item. The note
  `low-level-design.md` v2 adds the walk. Web search is on for the rounds and the review
  under `[agents] web_lookups`; the round tool cap is 150 and the round time cap is 1800
  seconds. The review closes the open round questions after the last round. A blocking item on a low-level TDD cannot be deferred
  (API 400, no Defer button); an advisory item can.
- **The upstream notice** (DEC-0016 amendment). While any document above is draft, a document
  shows a notice that names the nearest draft ancestor, and its Ratify is refused. Example:
  after a PRD save, the TDD and each low-level TDD say "The FRD is draft until a change above
  it is ratified; this document may be out of date". Before, only the direct child knew.
- **Cross-cutting Concerns** (slice 3c, on `feat/cross-cutting`). Declaration v14: a new
  required TDD section after NFR Conformance, with `area` (a tag of the 12 quality areas,
  `covers: true`), `entry` and `components`. The review has a new criterion,
  `cross-cutting`. A tag field can have `covers`: every value must appear, and the finding
  `tag-uncovered` is a completeness code, so Ratify needs every area. The loader fills
  `values_from` for tag fields. The design decide rounds walk the 12 quality areas and ask
  about an area that has a real choice. The design-details run writes one entry for each
  area; an open area choice becomes a question item on Design Decisions.
- **Prompt record**. Each prompt file has a frontmatter (`description`, `version`,
  `updated`, `hash`). `hash` is the first 12 characters of the sha256 of the body; the
  loader reads it, and a gate test checks it against the body and gives the new value
  after an edit. Each run saves `usage["prompts"]`: for each prompt file it used, the file
  name and its `hash`. The eval scripts open one
  record for each direct run. See `docs/components/prompt-versions.md`.
- `[agents] delete_transcripts`: a test or trial instance deletes the Claude transcript of each
  session when the session closes. The evals and the live tests always do this, so test runs
  leave no prompt text on disk. Off by default.
- **TDD decide-first** (on `feat/tdd-decide-first`). Declaration v13: a TDD option has
  `reuses`, the Design Summary has `not_built`, and the `simplest`, `component-cut` and
  `failure` criteria are sharper. Options: 2 or 3, with one decision question item. The
  `design` verb runs decide rounds: a round closes the questions it settled (`answered`)
  and replies in their threads (`replies`). The button is **Next design round** (a
  low-level TDD keeps **Draft the design**); the run status says "running a design round".
  Tool caps for each verb: describe 150, design 150, others 60. With `[agents]
  web_lookups` on, design rounds and TDD reviews can search the web; the queries and URLs
  go in the run's `usage["web_calls"]`, also on a failed run.
- **Web lookups, core** (on `feat/web-lookups`). The `lookup` verb (migration 0013), the
  marker reader, the gated, observed and URL modes with their caller rules, the item, and
  the reply on an earlier lookup item. `[agents] web_lookups` turns them on; it is off by
  default. `raise_items` and `reply` take an optional `run_id`, so a run writes under its
  own lock.
  A refused web call shows in the item as `refused: <query or URL>`. Tradewind pin
  `v0.16.1` (a fetch decision records its URL).
- **Agent profiles** (on `feat/agent-profiles`). `[agents.profiles]` and `[agents.verbs]`
  in `meridian.toml`: one Tradewind profile for each agent profile, and each run uses the
  profile of its verb. Codex always runs read-only. `api_key_file` is only for LangChain.
  `[models]` alone still works. Cursor is refused for now: Tradewind's Cursor backend
  gives no structured output. Tradewind is pinned at v0.16.0. `MERIDIAN_EVAL_BACKEND`
  sets the backend for the evals.
- **FRD: user stories and real questions** (on `feat/frd-prompts`). Extract writes one
  user story for each feature, in the feature's suggestion, so accepting the feature
  brings its story. The details verb asks instead of guessing: for each fact it needs and
  does not have, it adds an Open Questions entry and raises one question item, as the
  design verbs do; the entry goes in the suggestion of the requirement or NFR that needs
  it. On the owner's ratified "Import PRD": user stories 0 → 3 after
  extract; Open Questions from details 2 → 12, among them "a Markdown or PDF that is not a
  PRD: fail or draft?" (`claude-sonnet-5-5`, one run each).
- **Prompt evals** (on `feat/prompt-evals`). `packages/meridian-core/evals/`: E1 reviews a
  PRD with five planted defects; E2 drafts a PRD from a thin brief against a simulated
  owner's intent: draft first, ask first (one round of questions) or interview (one
  question at a time). `review_eval.py … clean` reviews the same PRD with the defects
  fixed. They call a real model; CI never runs them (`evals/README.md`).
- **`scripts/service.sh`: start, stop and restart the API and the web app** (on
  `feat/service-script`). `start|stop|restart [api|web] [--mode dev|prod]`, `status` and
  `logs`; each part runs in the background, so the script returns. A start syncs the
  dependencies first and waits until the part answers. PID files and logs are in `.run/`.
- **Low-level TDD slice 2: Draft the design** (on `feat/lltdd-slice-2`). Migration 0012
  (the verb `low-level-design`); **Draft the design** on a low-level TDD: one agent run
  makes one suggestion that fills every section except the Parent TDD link (a repair turn
  when it gives two or none); every run on a document of the `design` stream (TDD and
  low-level TDD) reads the sources; the tool-limit finding of a low-level TDD lands on
  Open Questions; the PRD is "the parent's grandparent" in a low-level prompt;
  `POST /documents/{id}/low-level-design` and the flag `can_low_level_design`. Live test:
  `test_low_level_design_live.py`. Restart `meridian serve` after pulling.
- **Low-level TDD slice 1: the type, Start per component, the state and the unclaimed
  list** (on `feat/lltdd-slice-1`). Declaration v10 (the type `low-level-tdd` and the
  `Field` key `claims`); migration 0011 (the `component` column and
  `document_one_per_component`, `revision.item_hashes` and `revision.cites`, filled for
  every existing revision; a low-level TDD goes draft only when an item it cites changes,
  DEC-0022 ruling 2); `children_of` replaces `child_of`; **Start the low-level TDD** on
  each component of a ratified TDD; the document read gives `children` (`child_id` is
  removed), `child_item_section`, `can_start_items` and `unclaimed`; the page line "Not
  taken by a low-level TDD: ...". Restart `meridian serve` after pulling.
- **High-level TDD slice 4: the decisions and the gate** (on `feat/tdd-slice-4`).
  Migration 0010 (the `decisions` verb); `meridian serve` builds a Binnacle client on
  Meridian's pool, migrates it, and adds the domain `architecture`; Ratify of a TDD starts a
  `decisions` run that records the chosen option and each decided design decision in
  Binnacle; **Promote** and **Decline** (reason required) on the TDD page; **Record the
  decisions**; the TDD review reads Binnacle's promoted and provisional decisions (a
  contradiction is a `conflict` finding); the gate names what it cannot check ("Not
  checked:"). Live test: `test_decisions_live.py`. Restart `meridian serve` after pulling.
- **High-level TDD slice 3: the design and the details** (on `feat/tdd-slice-3`).
  Declaration v9 (a `ref` may name a section of any ancestor, or a list of sections; the
  generic `settle` rule on Design Decisions; `realizes`, `driven_by`, `contract` and the NFR
  ref on the TDD); migration 0009 (the verbs `design` and `design-details`); **Draft the
  design** and **Draft the details**; a TDD is checked against the FRD and the PRD that the
  FRD pins; Ratify refuses a REQ or NFR that nothing covers, a `pending` decision, and a
  contract that no delta entry names; the coverage list is generic. Live tests:
  `test_design_live.py`. Restart `meridian serve` after pulling.
- **High-level TDD slice 2: comments on any block, and solution options** (on
  `feat/tdd-slice-2`). Declaration v8 with the generic `choice` rule (used by Solution
  Options); migration 0008 (the `options` verb); a comment on any block of any document,
  with Reply, Answer and suggest, and Close; **Propose options** (3 to 5 candidate options,
  and Open Questions entries for missing facts); the side-by-side comparison. Live test:
  `test_options_live.py`. Restart `meridian serve` after pulling.
- **High-level TDD slice 1: start the TDD and describe the current architecture** (on
  `feat/tdd-slice-1`;
  [DEC-0023](docs/decisions/DEC-0023-describe-runs-read-named-sources.md)). Declaration v7
  (the `tdd` type); migration 0007 (Start the TDD, one for each FRD); `[[sources]]` in
  `meridian.toml`; three read tools over Git at a pinned commit (`list_files`, `read_file`,
  `search`); a counting broker (60 calls); the `describe` verb with an evidence check
  (`<source>@<commit>:<path>`); the API and the pages (Start the TDD, Open the TDD,
  Describe). Every agent run on a TDD (describe, revise, answer, review) gets the read
  tools; PRD and FRD runs get none. A `parent_changed` review of a TDD reads the FRD's
  diff. Live tests: `test_describe_live.py`, which uses the PRD of `test_extract_live.py`.
  Restart `meridian serve` after pulling.
- **The TDD levels are separate documents, and a low-level TDD goes draft only when an
  item it cites changes** (owner ruling, 2026-11-17;
  [DEC-0022](docs/decisions/DEC-0022-tdd-levels-and-invalidation-by-cited-item.md)).
  One high-level TDD for each PRD and FRD pair; one low-level TDD for each component it
  names. DEC-0016 stays for every other parent and child pair. The research behind it:
  [docs/research/tdd-structure-and-agent-help.md](docs/research/tdd-structure-and-agent-help.md).
- **Journey slice 4: the PRD changes under the FRD** (milestone 1, on
  `feat/journey-slice-4`). Migration 0006: an FRD is draft while its PRD is draft, and the
  review-request reason `parent_changed`. A PRD ratification raises `conflict` / `major`
  findings (author `engine:meridian`) for FRD references that no longer resolve, and asks
  for a `parent_changed` review that reads the PRD diff. FRD Ratify says "The PRD changed
  (revision N, not ratified)"; PRD Ratify is refused while a run works on the FRD; saves are
  refused only for new failures, and FRD Ratify is refused while any reference into the
  PRD does not resolve. The FRD page shows the same message. Restart
  `meridian serve` after pulling.
- **Journey slice 3: extract features, the FRD and draft details** (milestone 1, on
  `feat/journey-slice-3`). Declaration v6 (one FRD of features); ids numbered under a stem
  (`NFR-{prefix}-NNN.N`); a parent-aware check, so references resolve into the PRD and
  unclaimed goals refuse only Ratify; migration 0005 (one FRD for each PRD; `feature_node`
  and `document.feature_node_id` removed,
  [DEC-0021](docs/decisions/DEC-0021-one-frd-per-prd.md)); extract and draft-details runs
  with their prompts in Markdown; `POST /documents/{id}/extract`, `.../features/{feature_id}/details`
  and `.../sections/{section_id}/items`; the page gains Extract features, Open the FRD, Parent
  PRD, Draft details, Goal coverage, Add, and an editor for acceptance criteria. The live
  test for extract skips unless `MERIDIAN_RUN_AGENT_LIVE=1`. Restart `meridian serve` after
  pulling.
- **Journey slice 2: revise, review and the balance acts** (milestone 1, on
  `feat/journey-slice-2`). Two check levels (shape and completeness) and the ratify gate;
  declaration v5 with the `finding` kind; deferral and requested reviews, reopen once and
  overrule ([DEC-0019](docs/decisions/DEC-0019-human-and-agent-balance-on-items.md));
  suggestions, where accept saves at once and a changed block marks a suggestion out of
  date ([DEC-0020](docs/decisions/DEC-0020-accept-saves-at-once.md)); revise and review
  runs with their prompts in Markdown; the slice-2 API and document page. Migration 0004.
  Live tests for revise and review skip unless `MERIDIAN_RUN_AGENT_LIVE=1`.
- **Journey slice 1: a PRD draft by an isolated agent** (milestone 1, on
  `feat/journey-slice-1`). Adds `meridian serve` and `meridian.toml`; agent runs and the
  per-document run lock (migration 0003); the isolated Claude engine through Tradewind 0.14;
  the PRD draft runner with its repair loop; Meridian assigns the item ids; the slice-1 API
  and portal pages; the test-database guard and a throwaway Docker database. Live tests
  (`packages/meridian-core/tests/live`) skip unless `MERIDIAN_RUN_AGENT_LIVE=1`.
- **Feature extraction applies a split rule and a merge rule** (owner ruling,
  2026-11-16; [DEC-0014](docs/decisions/DEC-0014-feature-split-and-merge-rules.md)).
  DEC-0007 stays: one FRD for each accepted feature node. Split when "each
  feature delivers value independently, or different roles own the work";
  merge when "the requirements break without each other, complete one task
  together, or fit naturally into one sentence" (8090's wording). FR-1.14a
  and authoring-pipeline piece 6 name them; the extraction prompt will carry
  them.
- **Milestone-1 design: the PRD → FRD journey** (`docs/components/prd-frd-journey.md`,
  for the owner's approval). It designs authoring-pipeline pieces 4 to 6 as four
  slices, with the owner's decisions on every critical and major review finding.
  New records: DEC-0015 (the local Postgres is production; Docker only for tests),
  DEC-0016 (a parent save makes its children draft; amends storage §6), DEC-0017
  (the operator settles each feature and can add one; replaces DEC-0011 ruling 2's
  feature-set row), DEC-0018 (Meridian's agents run isolated, Claude only in
  milestone 1), DEC-0019 (neither the human nor the agent has the last word alone
  on an item; amends piece 4, decisions 4, 6 and 7), DEC-0020 (each agent suggestion is accepted on its own, and accept
  saves at once; replaces DEC-0012's whole-proposal mechanics), DEC-0021 (one FRD for
  each PRD, with one feature item for each feature; replaces DEC-0007's one FRD for
  each feature and DEC-0017). REQUIREMENTS FR-1.2, FR-1.6, FR-1.11, FR-1.13 and
  FR-1.14 to FR-1.14f, ARCHITECTURE §4 and §5.2a, and the storage and pipeline
  records are amended to match.

### Fixed
- **Fewer repair attempts on mentions and anchors** (on `feat/frd-prompts`). The
  instructions and the `mention-malformed` repair now state the form (`#` then lowercase
  letters, digits and hyphens, such as `#search-api`); before, agents guessed
  `#Import-agent`, then `#ImportAgent`, and lost two of three attempts. A review item that
  names an id in the wrong section now gets a repair that names the id's section ("…;
  REQ-PRI-021 is in functional-requirements"), and the instructions say to name the
  section that holds the item. Measured on the same FRD flow: repair turns 5 → 1, no
  mention or anchor repair, and the FRD reached ratification in 10 minutes.
- **Drafts and revises no longer fail on review-item anchors** (on `feat/prompt-evals`).
  The instructions for every verb now say to name an item by its id (by its label in a
  first draft), an item that has neither as `#1`, `#2`, …, and that a forced rating also
  holds for an item on a whole section. Extract raises its items on whole sections, since
  the FRD has no items yet. A revise raises no review item on text its own suggestions add
  or change (the owner's accept is the decision; a new item has no block to anchor to),
  only one `question` on Open Questions for each entry it adds, `blocking` when the section
  holds an ARCH-DETERMINING entry; the answer verb's "raise no new items" keeps that
  exception. Before, 3 of 6 PRD drafts failed after 3 attempts, and 5 of 12 revises; after,
  8 of 8 drafts and 8 of 8 revises succeeded (`claude-sonnet-5-5`, `evals/draft_eval.py`).
- **Audit fixes** (on `fix/audit`).
  - The sweep records decisions under the source `meridian-portal`, not `meridian` (the
    ingested `docs/decisions` source): a promoted swept decision no longer breaks the
    ingest count check. Records swept before keep `meridian`: a swept decision that was
    promoted before this change still breaks the check until its source is changed by
    hand.
  - Promote and Decline file the missing promotion request for a waiting decision that
    has none (a run that stopped between `record` and `recommend`).
  - A label of an agent's draft or suggestion is checked per section: the same label in
    two sections is no longer `id-duplicate`; a label that names another item of its
    section (a saved id, or the label of another insert or replace) is.
  - An insert at the end no longer anchors to a block that the same suggestion deletes.
  - The web edit box writes a list one entry per line, so an entry with a comma stays one
    entry; every text field is a textarea, so a line break survives.
  - An unexpected API error is a 500 that the portal can read (it said "Failed to
    fetch"); a Binnacle refusal is a 409 (an unknown decision or item a 404). On a
    127.0.0.1 bind, the API answers only the Host names `127.0.0.1` and `localhost`
    (DNS rebinding).
  - The gate checks that `api.d.ts` matches `openapi.json`.
  - The journey doc and ARCHITECTURE no longer name `parent_revision_id`, which no code
    has: a PRD change reaches the FRD through the `parent_changed` review.
  - Removed: the `split` and `merge` change ops (no caller). One copy each of the field
    normalizer, the `ItemOut` and `DocumentSummary` builders, and the decision scripts'
    preflight (`scripts/decisions-preflight.py`).

### Changed
- **Agents ask or decide by one rule** (on `feat/ask-or-decide`). `revise-system.md`
  gains "Ask or decide", which the details, design, design-details, options and
  low-level-design lines now point to. Facts: general knowledge is used without asking; a
  specific public fact only in a reason marked "From general knowledge, not checked
  against a source"; a fact about the owner's organization, users, systems or data is
  always asked. Choices: an owner's choice (what a user can or cannot do, a goal, a
  metric, a non-goal, a ratification rule, a conflict in the parent) is asked; a smaller
  choice is decided only inside what the parent states, with the passage and its pros
  and cons; in doubt, ask. "No preference" closes a choice (an ARCH-DETERMINING one with
  two options and a recommendation), never a fact. On the owner's ratified "Import PRD"
  FRD flow (`claude-sonnet-5-5`, one run each): owner answers 54 → 29, answers to
  questions 32 (9 questions, asked again each cycle) → 6 (5 questions).
- **Agents write in ASD-STE100, and a suggestion gives pros and cons** (on
  `feat/prompt-evals`). `prompts/ste.md` starts every verb's system prompt (one place,
  `DraftRunner`): the document text, notes, replies and reasons in Simplified Technical
  English; quotes, the owner's words, names, ids, given values and technical terms stay as
  written. A suggestion's reason names each choice the owner did not state, with its pros
  and cons; a suggestion that only puts the owner's answer in says so in one sentence.
- **Faster tests: one migrated schema per session, and a cached declaration** (on
  `perf/gate-fixtures`). The core and API `meridian_store` fixtures migrate one schema per
  test session and empty its tables before each test; a test marked `fresh_schema` (the
  three that roll migrations back) still gets its own. `load_declaration` caches each
  version, so the gate, ratify and review no longer parse the YAML on every call (about
  70 ms each). Measured serially on a 10-core Mac: core 226 s → 45 s, API 61 s → 17 s.
- **The gate runs the core and API tests in parallel** (on `perf/gate-speed`).
  `pytest-xdist` joins the dev group; `scripts/check.sh` runs those two suites with
  `-n auto --maxprocesses 8`. Measured on a 10-core Mac: core 226 s → 49 s, API 61 s →
  15 s, the full gate 358 s → 83 s. Run `uv sync --all-packages` after pulling.
- **The blueprint is renamed TDD (technical design document)** (owner ruling,
  2026-11-15; [DEC-0013](docs/decisions/DEC-0013-blueprint-is-renamed-tdd.md),
  which supersedes no record; their "blueprint" reads TDD). The document type value is `tdd`: `STREAM_TYPES`, and the
  `document.doc_type` CHECK in migration `0002-tdd-rename.py` (existing
  `blueprint` rows become `tdd`). Declaration v4 is v3 with `goes_to: tdd` and the
  TDD wording; v3 is frozen and keeps `blueprint`, which the loader accepts only
  for versions up to 3. New documents and revisions record `declaration_version`
  4. FR and section numbers do not change.
- **Declaration v3: striking text out is a change** (owner ruling, 2026-11-15).
  v2 strips strikethrough, so `~~MUST encrypt~~` and `MUST encrypt` have one
  normalized text and one content hash, and a struck-out requirement is
  invisible. v3 is v2 with `version: 3` and `normalization: strip: [emphasis,
  strong]`; nothing else changes (a test compares the two), and the format
  instructions are unchanged. New documents and revisions record
  `declaration_version` 3. `v1.yaml` and `v2.yaml` are frozen and keep their pins;
  v3's pin is added. A stored revision keeps its own declaration's rules: a v2
  revision's hash still treats strikethrough as presentation. A draft's next
  save under v3 re-derives its untouched blocks' normalized text from their
  markdown, so a block struck under v2 is struck in the v3 revision, and
  carry-forward compares both sides under v3. The revision-to-revision diff
  reads each revision under its own declaration. To remove a requirement or
  section, delete its block; do not strike it out.
- **The storage piece is designed, and the operator may edit block text**
  ([DEC-0012](docs/decisions/DEC-0012-block-editing-and-saves.md), partially
  replacing DEC-0011's direction-only rule;
  [docs/components/document-storage.md](docs/components/document-storage.md)).
  Proposals and saves replace per-round accept; saves are the operator's act
  alone; blocks carry authored markdown plus frozen normalized text (emphasis
  is presentation, links are content); document state is derived, never
  stored; ratification becomes an event log pinning parent ratifications;
  review items, findings and comments share block-anchored threads with
  header blocks for section- and document-level anchors. REQUIREMENTS
  FR-1.6, FR-1.7 and FR-1.8 restated. Design only; no code.
- **The workspace splits into `packages/` and `apps/`** (owner review,
  2026-11-14): `meridian-store` and `meridian-integrations` fold into
  `meridian-core` as `meridian.adapters.store` and
  `meridian.adapters.integrations`; `meridian-router` becomes
  `apps/meridian-api` (module `meridian.adapters.api`); `meridian-cli` and
  `meridian-web` move under `apps/`. Three Python distributions instead of
  five; no behaviour change.
- **The MVP web surface grows from review to authoring by direction**
  ([DEC-0011](docs/decisions/DEC-0011-authoring-by-direction-in-the-browser.md),
  partially replacing DEC-0010's four-action limit). The operator types briefs,
  block comments and finding reasons in the browser; Meridian's own agents
  write every proposal; accepting a revision and ratifying a document become
  two acts. Still no editor, and the CLI stays deferred. REQUIREMENTS FR-6.4,
  ARCHITECTURE §6 and PROJECT.md reconciled.
- **The MVP surface is `meridian-web`'s review views; documents are DB-stored
  from the first step** ([DEC-0010](docs/decisions/DEC-0010-web-review-surface-and-db-stored-documents.md),
  partially replacing DEC-0008's CLI-as-surface and artifacts-are-files rulings;
  decision records stay on files, and the control case becomes the FLEET-0001
  Binnacle widening). REQUIREMENTS §5 re-defers the CLI as a pipeline surface
  and adds FR-6.4 (the four-verb review surface); ARCHITECTURE §6 moves the MVP
  surface to `meridian-web`. PROJECT.md: step 1b is unblocked — binnacle
  ADR 0002's partial-replacement support shipped in binnacle-core.
- **Finding severities are defined and the document-model declaration is
  designed** ([docs/components/document-model-declaration.md](docs/components/document-model-declaration.md),
  [docs/components/authoring-pipeline.md](docs/components/authoring-pipeline.md)).
  REQUIREMENTS FR-1.6 names three severities (blocking, major, advisory) with
  their effect on a transition and extends findings to the items a drafting
  agent raises; FR-1.16 adds versioning, finding kinds and lanes to the
  declaration; new FR-1.17 keeps each drafting assistant in its own document's
  lane; FR-1.9, FR-1.11 and FR-1.13 no longer say "when/shall" where FR-1.3b
  defines criterion shapes. Design only; no code.
- **The step-2 design amended after the owner's adversarial review**
  (2026-11-14, five issues, each settled with the owner): document content is
  blocks with Meridian-minted ids and carries the agent's review items,
  validated against the declared kinds, ratings and forced ratings; the output
  schema stays inside the LLM vendors' strict subset (`anyOf`, no regex — the
  checks enforce the rest) with criterion shapes as nested records; the
  declaration models are frozen strict pydantic models; a dotted id must share
  its referenced requirement's stem and no reference may name its own item;
  Grouping & Sequencing is directional (goal, relation, related_goals) and the
  Parent PRD link is system-populated. ARCHITECTURE §6 reorganises the
  workspace into `packages/` (meridian-core with store and integrations folded
  in, meridian-ui) and `apps/` (meridian-api, meridian-cli, meridian-web);
  wiring `output_schema` through Tradewind's claude and langchain backends is
  recorded as a precondition of the PRD assistant. Design only; the moves and
  code land with the step-2 implementation.
- **REQUIREMENTS.md and ARCHITECTURE.md reconciled with Portolan `FLEET-0001`**
  (one store, 2026-11-07, which superseded DEC-0003 and amended DEC-0004):
  Binnacle is the one store, holding the knowledge graph alongside decisions —
  no separate Portolan module, no `portolan` schema (two schemas, not three),
  no `binnacle_ref_map` correspondence table. §0/P-4 custody language restated,
  grounding and §3.5 ingestion now target Binnacle's node store, §5.6's drain
  resolves to native node ids, and "Portolan" remains only as the system name.
  Doc reconciliation only; no requirement dropped, no design change beyond what
  FLEET-0001 already ruled.

### Added
- **Document storage** ([docs/components/document-storage.md](docs/components/document-storage.md)):
  the `meridian` schema (documents, append-only revisions, proposals, block-anchored
  threads, ratification as an event log, the outbox, derived document state) with yoyo
  migrations, the `MeridianStore` adapter, every authoring act as a service (create,
  submit, reject, save, comment and item settling, ratify, rendering and diffs), and the
  declaration freeze test. Tested against real PostgreSQL. ARCHITECTURE §4 and the
  RUNBOOK describe it; the outbox drainer, assistants, HTTP pages and extraction are
  later pieces. Hardened by the final reviews: a save names the proposal it saves
  (`ProposalPending`/`ProposalNotLive`, DEC-0012's lock); agents comment and raise
  items (`raise_items`) and threads record where they were raised; the normalizer is
  linear-time, size-bounded, idempotent and capped at 32 strip passes (a long run of
  underscores is fast-forwarded, not refused); door validation refuses control
  characters (review-item notes included) and forged markers and lines that open
  CommonMark structure (ATX or setext headings, `-`/`*`/`+ id:` item lines, raw HTML
  that runs to the end, and fences or HTML comments the text leaves open), at any
  depth inside list items and block quotes too (`- # h`, `> - id:`), reported
  as located `door-*` findings on submissions and saves; threads follow a
  delete-and-reinsert of the same content to a block newly minted in their section,
  with an engine note naming the move; the items snapshot is verified inside the
  ratification transaction, and the independent-edit lock inside the save's; change
  lists never write system sections; only a named human creates documents or rejects
  proposals; a comment and its message land together. The ratification gate follows
  the owner's rulings (2026-11-15): an open major item refuses ratification like a
  blocking one until it is closed, and the one-acknowledgement shortcut is gone
  (`ratify` has no `acknowledge_majors`; the ratification row has no
  `majors_acknowledged_by/at`; FR-1.6 restated), and no ratification while a review
  is pending: every save, and every rejection of a blocking or major item, writes a
  `review_request` in its transaction, ratification is refused while any is
  incomplete (re-checked under the document lock), and only an `engine:` actor
  records one complete (`complete_review`). **Declaration v2** carries the ruling into
  the declaration, so the agent's format instructions stop promising an
  acknowledgement: `major` is `ratification: refuse` ("It matters. Ratification is
  refused while the item is open."), nothing else changes, and new documents and
  revisions record `declaration_version` 2. `v1.yaml` is frozen and pinned unchanged
  (every pin is now checked against its file). The gate reads each open item's
  effect from the revision's own declaration and gates on anything but `none`; v1's
  `acknowledge` gates like `refuse`, since the acknowledgement no longer exists.
- **The document-model declaration, and everything generated from it**
  (FR-1.16, DEC-0008 step 2): `v1.yaml` in `meridian-core` declares the PRD and
  the FRD — sections, fields, id patterns, criterion shapes, review-item kinds,
  ratings and lanes — and the template, the single-document checks, the agent
  output schema (vendor-strict subset) and the format instructions are produced
  from it at run time by generators that name no document type (an architecture
  test proves it). `meridian docmodel show <type>
  (--template|--checks|--schema|--instructions)` prints them. Deferred to the
  storage piece: cross-document checks and the version freeze.
- **`meridian decisions ingest`** (DEC-0008 step 1b): lints the fleet, maps each
  accepted or superseded record onto Binnacle's long-term tier, records, links the
  replacements, verifies the stored statuses, links and counts, then embeds. `--dry-run`
  prints the plan with no database and no extra; `--json`; exit 0 clean, 1 findings,
  2 could not run. `scripts/ingest-decisions.sh` is the fleet-scoped entry, and
  `docs/RUNBOOK.md` has the finding codes and their repairs. `--accept-drift` and the
  moved-path update are deferred until binnacle-core has a metadata verb.
- **Embedder adapter** in `meridian-integrations`: `BAAI/bge-m3` (pinned revision, 1024
  numbers per vector) through `sentence-transformers`, called directly and not through
  Tradewind. Model, revision and dimension are constants in the adapter.
- **Embedding rules** in ARCHITECTURE §6: one interface (`binnacle_core.Embedder`), one
  place that chooses (`open_store`), one contract and one model, so a service-backed
  embedder can be added later as one adapter and one setting. Written rules; no code.
- New dependencies:
  - `binnacle-core`, a git pin (`c26cefc`) in the root `pyproject.toml`, declared by
    `meridian-core` and `meridian-cli`: the store client the command writes through. It
    is not published.
  - `psycopg[binary,pool]==3.3.5` in `meridian-cli` (the pin `meridian-store` has): the
    command opens the store and catches the connection error.
  - `pgvector==0.5.0`, transitive through `binnacle-core`: the vector column.
  - the optional extra `embeddings = ["sentence-transformers==6.2.0"]` in
    `meridian-integrations`: the embedder runtime, with `torch`, `transformers`,
    `scikit-learn`, `scipy` and `numpy`. CI does not install it; install it with
    `uv sync --all-packages --extra embeddings`.
- `meridian-cli` now depends on `meridian-integrations` (for the embedder).
- `meridian-core`, `meridian-cli` and `meridian-integrations` are 0.2.0.
- `docs/components/decision-ingestion.md` amended and accepted: the actor in
  `application/identity.py`, the namespace UUID, `subjects`, `cites` and options
  mappings, accepted-and-superseded status filter, a third (embed) phase, drift and moved
  files reported and not written, the planned-count check, the corpus size (140 KB), and
  OQ-ing-1 resolved.
- `docs/ARCHITECTURE.md`: an embedding call is not an LLM or agent call.
- `docs/components/decision-ingestion.md` — the first component spec: DEC-0008
  step 1b, ingesting the fleet's decision records into Binnacle's long-term tier
  through `meridian decisions ingest`. Settles placement, deterministic identity,
  field mapping (the full body is kept, so nothing is lost), two-phase
  record-then-link, drift as a finding with `--accept-drift`, and a
  post-ingestion verification pass. The oracle comparison (FLEET-0002 §4) is M3
  work. Design only; no code.
- `scripts/lint-decisions.sh` — the fleet-scoped decision lint, deliberately separate
  from `check.sh` (which gates this repository only; the lint's unit tests already run
  there via pytest). `docs/RUNBOOK.md` — its first entries: running the lint, clearing
  stale citations with `reviewed_against` (never by editing the replaced record),
  `--update-counts` only after a clean run, exit 2 versus exit 1, and FLEET-0002's
  condition for retiring the graph checks.
- `decisions-counts.json` — last successful record count per source, committed so the
  count floor holds on a fresh clone.

### Fixed
- **A mutual partial pair is not a real relationship.** A and B each declaring a partial
  replacement of the other is now `mutual-partial-replacement` (error), whatever their
  dates. Binnacle `ADR 0002` defines replacement over primitives — a ruling that **was in
  force**, and a later decision taking a different position on it — and neither half of
  such a pair was ever in force before the other, so replacement between them is
  *undefined*, not merely rare; records written together partition scope. The previous
  "clean if both dates match" allowance mistook the `date` field being too coarse to show
  which record came first for a legitimate shape. One finding per pair (the pair is the
  defect; neither half is individually at fault), subject the lexicographically smaller
  id, naming both records and both parts, because the repair is to delete one of the two
  declarations. `replacement-predates-target` defers to it on exactly that reciprocal
  condition for exactly that edge — a backwards partial edge that merely touches a record
  which is elsewhere half of a mutual pair is still reported. **One-directional** same-day
  partial replacement stays legal.
- **One bad record is one finding, not a dead run.** A value PyYAML cannot construct
  (`date: 2026-13-01`, `2026-02-30`, `!!int 0x`, `!!bool maybe`, `!!timestamp nope`) escaped
  as `ValueError`, `KeyError` or `AttributeError`: a traceback at exit 1 and the rest of the
  fleet unchecked. It is now an `invalid-yaml` finding for that record (`invalid-registry`,
  exit 2, in the registry). The CLI's handler stays narrow, pinned by a test.
- `replacement-predates-target` no longer fires on *whole* edges of a supersession cycle
  (it duplicated `supersession-cycle` with a remedy that could not exist). A **partial**
  edge is never exempted: the cycle check walks whole `supersedes` only, so nothing else
  would report one, and a replacement recorded backwards on the wrong record left the
  corpus reading clean.
- A YAML merge key (`<<: *base`) is no longer rejected as a duplicate. A mapping carrying
  two of them is (`duplicate-field`, key `<<`): YAML 1.1 allows one per mapping and spells
  "merge several" `<<: [*a, *b]`, which is accepted.
- A supersession chain over 400 records is a `supersession-chain-too-deep` finding rather
  than a `RecursionError`. The finding and the walk agree at the boundary — a chain is
  either walked or reported, never both — and a chain running into a cycle is left to
  `supersession-cycle` alone.
- An unreadable registered source directory exits 2 instead of looking empty.
- **Duplicate front-matter keys are rejected** (`duplicate-field`, at any depth, for any
  key). `yaml.safe_load` kept the last silently, so a second `cites: []` turned a correctly
  reported `stale-citation` into `no findings`, exit 0. The registry loader rejects them too.
- **A replacement may not predate its target** (`replacement-predates-target`, error,
  whole and partial alike). Same-day is allowed. One mistyped date on a replacer used to
  silence every finding it should raise.
- **Unreadable files and directories, deeply nested YAML, and an unwalkable `fleet_root`
  exit 2** (could not run), not 1 (findings exist).
- **A registered source yielding no records is reported** (`empty-source`, review), unless
  listed in `known_empty`.
- `unregistered-source` carries its `source`; the `known_empty` message no longer says
  "but" twice. Plan corrected (20 records, no `README.md`).

### Changed
- **Counts are state, not configuration.** `last_count` is gone from the registry and
  from `Source`; `decisions-registry.yaml` is purely declarative and never rewritten, so
  its comments survive (`--update-counts` used to delete the header comment). The
  counts file is written by `--update-counts`, read on every run (absent means first
  run, no floor), and an unusable one exits 2. `check_count_floor` and `lint_corpus`
  take the last counts as an argument. `render_registry` is removed; `load_counts` and
  `render_counts` replace it. A `last_count` left in a registry is now `invalid-registry`.
- `meridian-core` — whole and partial replacement between decisions, per binnacle
  `ADR 0002`: `supersedes_partial`, the `partially-superseded-citation` check, two
  status invariants, and **the date rule** — acknowledgement is required only for
  replacements dated strictly after the citing record, since a replacement that
  predates a record was context its author had. Self-partial replacement is refused; so is
  a mutual partial pair (see `mutual-partial-replacement` under Fixed).

- `docs/superpowers/plans/2026-11-06-decision-pipeline-lint.md` — the step-1a plan:
  front-matter schema, corpus assembly with `<source>:<local-id>` resolution,
  supersession and stale-citation checks, the source registry and its two
  detectors, adapters, the `meridian decisions lint` command, migration of the
  17 real records, and the local gate. Records that the corpus is 17 records
  rather than 28 (sextant's 14 ADRs are fixtures of analysed repositories under
  `examples/`), and distinguishes two scopes: repo-scoped unit tests run in CI,
  while the fleet-scoped corpus lint runs where the fleet is. Multi-repository
  checkout and a scheduled multi-checkout workflow are both rejected, since
  step 1b moves the corpus into Binnacle and removes the need for a filesystem
  view of six repositories.

- Monorepo scaffold (ARCHITECTURE §6) — seven packages under `packages/`, each
  with its own tool configuration and `CHANGELOG.md`, and no domain logic:
  Python (uv workspace, ≥3.13) `meridian-core` (`meridian.domain`,
  `meridian.application`), `meridian-store` (psycopg3 and yoyo declared, no
  schema), `meridian-integrations` (the `IssueTracker` Protocol of §5.5),
  `meridian-router` (`make_app()` and `GET /health`) and `meridian-cli` (the
  `meridian` entry point with `--version` and a `lint` placeholder); TypeScript
  (pnpm workspace) `meridian-ui` (Vite library build emitting types, React and
  `react-dom` only, one placeholder component) and `meridian-web` (Next.js App
  Router, one page reading `/health` through a generated-client placeholder
  module).
- The five Python distributions share one importable namespace, `meridian`,
  which is what lets ARCHITECTURE §3's layers contract name
  `meridian.adapters` → `meridian.application` → `meridian.domain` across
  distribution boundaries.
- Architecture tests (ARCHITECTURE §3), in
  `packages/meridian-core/tests/architecture/`: the import-linter contract set
  (layers, domain purity, driver-free application), the single-attestation-site
  check (P-5, DEC-0004 rule 6), the embedded-module boundary check (DEC-0004
  rule 2), the schema-boundary check (DEC-0004 rule 1) and the TypeScript
  dependency audits (DEC-0006, DEC-0009 rule 2). Every one of them passes
  vacuously against today's repository — there is no `Actor`, no SQL and no
  forbidden dependency to find — so each detector is additionally exercised
  against synthetic violations and each walk asserts it reached a non-empty
  source tree.
- `scripts/check.sh` — the quality gate, one section per package across both
  toolchains, with `python` and `web` arguments so CI's two jobs each run one
  half.
- `.pre-commit-config.yaml` — gitleaks, ruff, ruff-format and Biome, file-scoped
  so each language's hooks run only on its own files, plus a pre-push hook that
  runs `scripts/check.sh` whole.
- `.github/workflows/ci.yml` — a **python** job (uv sync, the Python half, a
  `pgvector/pgvector:pg18` service with `MERIDIAN_TEST_DSN`), a **web** job
  (pnpm install, the TypeScript half) and a **hooks** job, all behind one
  required `gate` job.
- DEC-0004 rule 2 ("nothing may import `binnacle_core.adapters` or
  `portolan_core.adapters`") is enforced by an AST import test rather than by
  import-linter, which rejects a submodule of an external package as a
  forbidden module; expressing it needs the module installed as a root package,
  and neither embedded module is a dependency yet. It moves into the
  import-linter config when one becomes a dependency.
- `docs/ARCHITECTURE.md` — the MVP spine: principles P-1–P-7, C4 L1/L2 views,
  the `meridian` schema (documents, append-only revisions, derived block index,
  threads/findings, ratification, delta entries, work orders, ticket links,
  mentions, outbox, gate runs), key interactions, package layout and
  technology, extension points, and pending decisions. Names import-linter as
  the architectural test framework per GUIDELINES §5.2.
- `docs/decisions/DEC-0003` — Binnacle and Portolan serve different pieces; no
  decision projection; Portolan holds the correspondence rather than Binnacle
  holding foreign ids. Supersedes DEC-0001's projection ruling.
- `docs/decisions/DEC-0004` — Binnacle and Portolan as embedded modules with
  six normative boundary rules (schemas, client-only access, no shared
  transactions, Meridian-owned pool, per-module migrations, one attestation
  site).
- `docs/decisions/DEC-0005` — the MVP ships without Portolan behind an
  ingestion outbox; Portolan v0 scope and the fast-follow obligations.
- `docs/decisions/DEC-0006` — Meridian builds the MVP UI; module UIs deferred
  with the constraints that keep them cheap.
- `docs/decisions/DEC-0009` — a running Node presentation tier is in the MVP.
  Three rules keep the attestation invariant: Python never accepts an asserted
  actor kind (it derives kind from the credential's provenance, and agents
  carry their own credential), the tier holds no application logic or data
  access, and its types are generated. Replaces the build-time-only position
  and clarifies NFR-1's "never a second backend". Rule 1 was amended the same
  day: Node MAY own the login flow, with `meridian-router` bound to local-only
  connections as the perimeter defence — the user-bound assertion is deferred
  to SSO rather than required now, since with one human operator a session
  mix-up is not a reachable failure.
- `docs/decisions/DEC-0008` — Meridian is built with Meridian, CLI-first,
  starting from the **decision pipeline** rather than the PRD pipeline: the
  corpus (28 decision records across six repos), the system of record
  (Binnacle) and the gate (PR review) all already exist. Un-defers the CLI as
  an adapter, declares the document model single-sourced, and records the
  accepted risks.
- `docs/REQUIREMENTS.md` — FR-1.3a (checks run over data, never parsed prose),
  FR-1.3b (acceptance criteria typed by shape: behavioural, threshold,
  invariant), FR-1.15 (no agent output surfaced before passing its own
  deterministic checks), FR-1.16 (one declaration for the document model, with
  templates, lints and agent instructions generated from it).
- `docs/decisions/DEC-0008` — also records the temporary decision-source
  registry with three observable exit triggers and two detectors (per-source
  count floor; unregistered-sibling check), the cross-repository decision id
  form `<source>:<local-id>`, and the post-ingestion authority rule (a change
  of mind supersedes; it never edits an ingested record).
- `docs/decisions/DEC-0007` — the FRD boundary is own-acceptance-criteria and
  own-blueprint, not specificity; FRDs stay flat (a deliberate divergence from
  8090's nested Feature Requirements) and are **extracted, not authored**.
- `docs/REQUIREMENTS.md` — FR-1.14/1.14a/1.14b/1.14c: feature nodes, the FRD
  test, identity disposition across split and merge, FRD→PRD provenance and
  the product-level coverage lint.
- `docs/REQUIREMENTS.md` — FR-1.14d/1.14e/1.14f: extraction's inputs (a
  ratified PRD revision as the material; Sextant, Binnacle, source artifacts
  and later Portolan as optional gap-aware grounding), the altitude rule
  barring raw code and file paths, and the ratified-revision ordering rule
  with FR-5.3-style advisory review on later PRD amendment.
- `docs/ARCHITECTURE.md` — `feature_node` table, `document.feature_node_id`
  required for FRDs, and §5.2a feature extraction.
- `docs/ARCHITECTURE.md` §6 — rewritten for a **polyglot monorepo**: dual uv +
  pnpm workspaces over one `packages/` directory following `binnacle`'s
  precedent, per-package tool config and CHANGELOGs, `check.sh` orchestrating
  both toolchains, split python/web CI jobs, the `meridian-cli` and
  `meridian-web` packages, Node as a build-time-only dependency (an attestation
  decision, not a preference), generated-not-mirrored cross-language types, and
  DEC-0006's component-library constraint enforced by package boundary.
- `docs/REQUIREMENTS.md` — FR-4.1d (`IssueTracker` port, MCP as one adapter),
  FR-5.5–5.8 (ingestion outbox, ratification-time backfill, structured
  unresolved mentions, shared embedding and as-of conventions), NFR-2a (UI
  ownership), NFR-7 (identity on the MVP path).
- `docs/REQUIREMENTS.md` — requirements seed for Meridian as the document
  pipeline (two streams, three grounding sources, gates, architecture delta,
  Portolan/Binnacle/Sextant/Waypoint/Tradewind integration contracts).
- `docs/decisions/DEC-0001` — Binnacle/Portolan: separate custody, converged
  graph, projection of promoted decisions, revisit trigger.
- `docs/decisions/DEC-0002` — Meridian/Waypoint division of labor, ticket as
  the handoff, revisit trigger (cloud execution).
- `docs/PROJECT.md`, `CHANGELOG.md` scaffolding per GUIDELINES §5.

### Changed
- `docs/decisions/DEC-0003` — marked **superseded** by Portolan `FLEET-0001`: the
  separation of Binnacle and Portolan is reversed in favour of one store. Records
  what survives (the rejection of a projection) and what was wrong (the claim that
  the two needed differently-shaped relationship vocabularies).
- `docs/decisions/DEC-0004` — **amended**: two schemas rather than three, since
  Binnacle now holds the document and entity graph; every boundary rule otherwise
  stands.

- `docs/ARCHITECTURE.md` §6 — documents what the scaffold established: one
  importable `meridian` namespace (PEP 420) across five Python distributions,
  which is what makes §3's layering contracts expressible, with its mypy
  consequences; the one §3 contract that cannot be an import-linter contract
  (DEC-0004 rule 2, implemented as an AST test); and React 19 / Biome 2 as a
  deliberate divergence from parked `binnacle-ui`.

- `docs/REQUIREMENTS.md` §0 — Meridian framed as the portal for Binnacle and
  Portolan, with custody explicitly unchanged and both embedded for the MVP.
- `docs/REQUIREMENTS.md` FR-1.8 — the `mdid`-marked serialization is now the
  storage format, not only the ratification boundary, so block identity exists
  from the first document.
- `docs/REQUIREMENTS.md` FR-4.2 — the MCP surface agents pull context through
  is Meridian's, covering all three modules, not Portolan's.
- `docs/REQUIREMENTS.md` NFR-6 — collaboration seams made normative
  (API-only writes, identity on every mutation, no single-writer assumption).
- `docs/REQUIREMENTS.md` §5 — Portolan grounding/ingestion and real-time
  collaborative editing recorded as deliberate MVP deferrals.
- `docs/REQUIREMENTS.md` OQ-2 — resolved: GitHub Issues first, as a native
  adapter behind FR-4.1d's port.
- `docs/REQUIREMENTS.md` FR-1.10 — PRD template rewritten as an annotated
  table of eleven sections, each with its content, its normative **role**
  (material for extraction / input / context / gate) and its consumer. Adds
  **Grouping & Sequencing** (must-ship-together and ordering constraints) and
  states Terminology as one-name-per-concept; both are decomposition inputs
  that previously had no home.
- `docs/REQUIREMENTS.md` FR-1.11 — FRD template rewritten as an annotated
  table of ten sections, each marked narrative or structured per FR-1.3. Adds
  **Goals Claimed** (the coverage lint needs the claim recorded, not inferred)
  and **Out of Scope** (flat FRDs have no parent to disambiguate siblings).
  Terminology is now PRD-only: a feature-local term signals the PRD should
  absorb it.
- `docs/REQUIREMENTS.md` FR-1.9/FR-1.13 — FR-1.9 no longer implies every
  document type has a terminology section; FR-1.13's lints are itemised and
  gain symmetric goal coverage (every FRD claims a goal, not only every goal
  being claimed) plus `#mention` syntactic resolvability.
- `docs/REQUIREMENTS.md` FR-1.13/1.14c/1.14d — corrected: the PRD's claimable
  unit is a **goal**, not a numbered requirement. `REQ-` ids are minted in the
  FRD (FR-1.11), so the coverage lint reads "every PRD goal is claimed by a
  feature node" and the PRD states outcomes rather than requirements of its own.
- `docs/REQUIREMENTS.md` §5 — the Meridian CLI is **un-deferred** and becomes
  the MVP surface, as an adapter over the application layer (DEC-0008).
- `docs/REQUIREMENTS.md` FR-1.2 — FRD flatness stated explicitly; FR-1.11's
  vestigial nested-feature "parent/child split test" replaced by FR-1.14a's
  decidable test. The two had contradicted each other.
- `docs/software_factory_analysis.md` — naming note added (Corpus → Portolan,
  Stratum → Sextant, Limen → Meridian).
