# Tests of iPhone and Mac apps: design (MERIDIAN-280)

Status: approved by the owner, 2026-12-28.

## Why

A run can build an app in the sandbox, but it cannot run the app's tests. Apple's tools give the app to macOS or to the
simulator, and these start it outside the sandbox. Without test results the agent does not know if its code works.

Owner's choice, 2026-12-28: "B", run the app tests outside the sandbox, with a switch on the Settings page that is off by default,
only for repos with an Xcode project.

## Goals

- The coding session, the check on the base commit, the gate and the reviewers can run the unit tests of an iPhone or a Mac app.
- Only the finished app and its tests run outside. The build, with its scripts and packages, stays in the sandbox.
- With the switch off, nothing of a run starts outside the sandbox.

## Not in this work

- A real iPhone, and signing for the App Store.
- UI tests. On a Mac they need a permission from a person. Meridian skips a UI test target, and the output says so.
- A repo without an `.xcodeproj` in Git, because a tool makes it (XcodeGen, Tuist).
- Planted bugs in Swift (MERIDIAN-279). A virtual machine for each run (MERIDIAN-142).

## Facts, tested on 2026-12-28 (macOS 27.3, Xcode 27.3, `srt` 0.0.83, a small sample app)

1. `xcodebuild build-for-testing` works in Meridian's sandbox, for the Mac and for the simulator. It needs the Swift names in the temp folder.
2. `xcodebuild test-without-building -xctestrun <file>` outside the sandbox then runs those tests: both pass.
3. A test that runs so can read and write files of the account, and it can reach any website.
4. `xcodebuild test` in the sandbox fails, also with the Apple test services permitted.
5. A more real app (an image catalog, a package from GitHub, a script phase) also builds in the sandbox for both platforms, with:
   - `CFFIXED_USER_HOME`, a home folder of the run's own: Xcode keeps the manifests of packages in `~/Library/Caches`;
   - `-clonedSourcePackagesDirPath` and `-packageCachePath` in the run folder, and `-IDEPackageSupportDisableManifestSandbox=YES`
     and `-IDEPackageSupportDisablePluginExecutionSandbox=YES`, because macOS refuses a sandbox in a sandbox;
   - more names in the temp folder, for the image tool: `actool-*`, `ibtoold-*`, `Untitled-*.uicatalog*`, and names that are a UUID.
6. Macros, a project with a developer team, storyboards and xib files also build. The plan has a table of what each needs.

## Approaches

| | How | For | Against |
|---|---|---|---|
| **1. A helper command (recommended)** | Meridian gives the run the command `meridian-app-test`. The command asks Meridian to run the tests, and Meridian runs only `test-without-building` | One way for all four places. Build scripts and packages stay in the sandbox. Meridian records each start outside | A new small component. The check command differs from the one in CI |
| 2. The full `xcodebuild` command outside | The sandbox makes an exception for `xcodebuild` | Less code. The command of CI works as it is | Build scripts and packages also run outside. Two mechanisms (session and gate), and a change in Tradewind |

## Design (approach 1)

A check command of a repo is then, for example:

    xcodebuild build-for-testing -scheme Shop -destination 'generic/platform=iOS Simulator' -derivedDataPath "$APP_BUILD" &&
    meridian-app-test --platform ios "$APP_BUILD"

- **`AppTests`** is a new component with one job: it runs the tests of one run outside the sandbox. It takes a request from the run folder,
  checks it, starts `xcodebuild test-without-building`, and writes the output and the exit code back.
- **`meridian-app-test`** is the small command in the sandbox. It writes the request, waits, prints the output and ends with the same exit
  code. The two talk through files in the run folder, so the sandbox needs no new permission.
- **A request has only** the platform (`ios` or `mac`), the build folder and optional names of tests. The product must be in the run folder, also after links are followed.
  Meridian makes the command itself; no text of the agent becomes an option.
- **No old result:** the build folder must have exactly one test product (`.xctestrun`). Meridian removes it after its tests, so a build that failed
  cannot pass with the product of an earlier build. A start in which no test ran is a failure.
- **The environment** outside holds only what `xcodebuild` needs. No key or token of Meridian is in it.
- **Simulator:** each step of a run (coding session, gate, review) gets a simulator of its own, and Meridian deletes it at the end of the step.
  At its start, Meridian deletes those that a crash left; it knows them by their name.
- **Mac app:** only one Mac test at a time in all runs. The app keeps its bundle ID, so its tests see the settings and data of a copy that
  the owner has installed. The text of the switch says this.
- **Time:** the helper command gives a sign of life each second. When it stops (a time limit, a cancel), Meridian stops the tests and the app. The time
  limits of the steps do not change.
- **When it is permitted:** macOS, the switch on, and an Xcode project in the **base commit**. A project that the agent adds does not count.
  If it is not permitted, the command says why and fails.
- **Record:** the run page shows each start outside the sandbox: the time, the platform and the result.
- **Switch off during a run:** Meridian reads the switch for each request, so nothing new starts after you switch it off. This is stricter than the Swift
  switch, which acts for each step.
- **Check command of a repo:** a change of the switch does not change the saved check command. With the switch off, `meridian-app-test` fails and says why,
  so a new run stops at the check on the base commit. The proposal of a check command sees the Xcode projects and their shared schemes.
- **Switch:** `app_tests_outside_sandbox = false` in `[development]`, and on the Settings page, section Development. Its text says what a test can reach.
- **Building:** a repo with an Xcode project gets the permission of MERIDIAN-278 and the names of fact 5, with the switch that exists (`swift_temp_folder`). So it
  also builds with the new switch off. Other programs can also use a UUID as a name, so a run can change such temporary files (as in MERIDIAN-282).
  The settings of fact 5 are in the environment of the run where Xcode permits it, else in the prompts.
- **Prompts:** the check proposal, the two plan prompts, the coding session and the reviewers learn the two steps, only when the tests are permitted.

## What the switch means for safety

With the switch on, code of a run works with the rights of the account. The agent writes the tests, so the checks on the request are not a
protection against a bad test: such a test can read Meridian's own secret files (the protection of MERIDIAN-283 does not apply to it).
The text of the switch says this. Use it only for repos that you trust.

An agent in a Gradle or C# repo has local ports on macOS, so it can reach `PUT /settings`. Owner's decision (2026-12-28): the switch can go on
only when no run works, and off at any time. What stays (low): a program that a coding session started in the background can live on after
its run (live check) and ask then.

## How we prove it

- Unit tests for the request checks, the limits, the record and each of the three conditions.
- First, before the rest: the facts "not tested" above, in a real sandbox. If one fails, stop and change the design.
- Live, not in CI: a sample iPhone app and a sample Mac app pass and fail as expected in the gate; with the switch off nothing starts outside;
  a real Claude session runs the tests; two runs at the same time.

## Left to the builder

The form of the request files, how the simulator model is chosen, and the text of the messages.
