# Planted bugs for Swift Implementation Plan (MERIDIAN-279)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** the planted-bugs step of the gate works on the files of a Swift package, and the gate sees a silenced or
deleted Swift test.

**Architecture:** one new adapter, `development/xcmutate.py`, in the list of `planters.py`, and one new entry in
`languages.py`. No change of the common contract. One new name in the Swift list of the sandbox.

**Spec:** `docs/superpowers/specs/2026-12-26-test-strength-design.md`.

## Global Constraints

- xcmutate **0.22.0** (the current release on 2026-12-28; look it up again before the build), from its GitHub release:
  `xcmutate-0.22.0-macos-universal.tar.gz`, sha256
  `c74855f375dd5ea0be1098f40f919f2bde87f55b61255927dae363d49d80154a`. No local ports.
- An adapter only starts its tool and reads its report. It does not import `coding.py`.
- A report is data that the agent's tests could change: a wrong shape is `NotDone("report", ...)`, never an error.
- No CI test starts the real tool. The live test runs with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## The choice of the tool

Both ran on the same package in the real sandbox.

| | xcmutate 0.22.0 | Muter 17 |
|---|---|---|
| Which code | the changed lines (`--since`) | whole files |
| Code under `#if os(Linux)` | left out, with the reason | reported as "not caught": a false finding |
| Code that no test runs | a result of its own | a separate coverage step, not tried in the sandbox |
| Time limit | an option; it keeps the results | no option for it |
| Kinds of changes | 19, and arithmetic as an option | 4 |
| Where it works | in a folder that we name | in `<repo>_mutated`, beside the clone |
| Use | 46 stars, one maintainer, first release November 2026 | 584 stars, since 2018 |

xcmutate. Its risk is its age: a later release can change the report. The version and the checksum are fixed, it runs
only in the sandbox, and all that knows it is one file. Muter stays the way back.

## Facts, tested with the real tool on 2026-12-28

1. `--runner swiftpm` uses `swift build` and `swift test`, so it needs no xcodebuild. XCTest and Swift Testing both
   count, also a test in another target. A package in a subfolder with a path dependency outside it works: the tool
   copies the whole repo (the files that git knows).
2. Swift needs `--build-arg=--disable-sandbox --test-arg=--disable-sandbox`.
3. `SWIFTPM_BUILD_DIR` of the run moves the build away, and the tool then finds no tests: `env -u SWIFTPM_BUILD_DIR`.
4. The tool writes its short logs as `xcmutate-<UUID>.log` (or `xcmutate-xcrun-<UUID>.log`) in the account's temp folder,
   whatever TMPDIR says. Without that name in the sandbox it stops with "failed to start git".
5. `xcmutate.yml` of the repo can turn all off, and two config files stop the tool. `--config <own file>` and
   `--accepted <own path>` leave them out. `/dev/null` does not work as a config.
6. Exit 0: a report. 2 and no report: the build fails ("[build]"), no test target ("wrote no test product"), or the time
   limit came before the first bug. 6: the tests are red. 7: some bugs could not run. 64: a wrong option.
7. `--time-limit 26s` stops in about 1 s, and the report has the bugs that ran: `interrupted: true`, `pendingKeys`.
8. The report for Stryker joins the place of the operator with the change of the whole expression, so
   `mutationreport.py` would show "`>=` was changed to `n > 18`". The tool's own JSON (`version: 2`) has both pairs.
9. A bug that makes the test process crash is `Crash`, which is a caught bug.
10. The download takes 3 s and all its hosts are allowed already. A small package: build 11 s, then 2 s for each bug.
    `--shared-process` also works in the sandbox, 0.1 s for each bug but 12 s more to build; `auto` (the default) decides.
11. `// xcmutate:disable…` in the code turns bugs off. The report has them in `ignored`, with `disabled-by-comment`.

## Review Focus

- A line with an open finding that now has `// xcmutate:disable`: the finding does not become "fixed".
- A repo with two packages: one that fails does not hide the other. A changed file in no package: a note.
- A changed expression over two lines, where only the second line is new: the bug is on the new line.
- A SwiftUI view with `.disabled(isBusy)` is no silenced test; `@Test(.disabled("later"))` is one.
- The time limit in the build: "the time limit", not "cannot build".

### Task 1: The adapter

**Files:** Create `development/xcmutate.py`, `tests/unit/test_xcmutate.py`, a recorded report in the test data; modify
`planters.py`, `plantedbugs.py` (`.swift` leaves `_CODE`), `workspace.py`, the live test
`test_planted_bugs_live.py`, and the tests that use Swift as "no tool".

**Produces:** `class Xcmutate` with `language = "swift"`; `takes`: `.swift` files, not `Package.swift`,
`Package@swift-*.swift`, or below `Pods`, `Carthage`; `read_report(text, files) -> Tried`.

- [ ] `workspace.py`: `"xcmutate-*.log"` in `_SWIFT_TEMP`, with its reason in the comment.
- [ ] One run for each package (the nearest `Package.swift` above the file), through `run_each`. No package:
  `NotDone("runner", "no Swift package for the file")`. Not on macOS: `NotDone("runner", "the tool for Swift runs only on macOS")`.
- [ ] Download into `bench.out` with `curl -fsSL`, check with `shasum -a 256 -c`, `tar xzf`. A failure is
  `NotDone("tool", "xcmutate cannot be downloaded")`.
- [ ] Config in `bench.out`: `aridCalls` for logging (`log`, `logger`, `Logger`). Command: `env -u SWIFTPM_BUILD_DIR
  xcmutate run --runner swiftpm --package . --since <bench.base> --config … --accepted … --work-dir <folder in bench.out>
  --enable-operator arithmetic --time-limit <the time left minus 10 s>s --report json:<file in bench.out>` and fact 2.
- [ ] Results: `Killed`, `Crash`, `Timeout` caught; `Survived` not caught; `NotReached` no test; others left out.
- [ ] Line: the first asked line in `regionLines`, `last` its end. `change`: "`<original>` was changed to
  `<replacement>`"; when `original` is only an operator, `originalExpression` and `mutatedExpression`; when `replacement` is
  empty, "`<original>` was removed".
- [ ] `ignored` goes to `left_out`: `inactive-if-config` "not in the build of the tests on this system",
  `disabled-by-comment` "a comment turns the bugs off". `excluded.files` goes to `not_tried`, with a note for generated files.
- [ ] `interrupted` gives `complete=False`. The reasons of fact 6: `baseline`, `no_tests`, `tool` ("Swift cannot build the
  package with `swift build`"), and `TimeoutError`.
- [ ] Live cases: caught, not caught, no test, `#if os(Linux)`, a test in another target, both test libraries, a package in
  a folder with a path dependency, a crash, the time limit after the first bug. One package for as many cases as possible.
- [ ] Commit.

### Task 2: Silenced and deleted Swift tests

**Files:** modify `languages.py`, `tests/unit/test_languages.py` (or the file that has the cases of the other languages).

- [ ] `_SWIFT`: code `.swift`; test files `*Test.swift`, `*Tests.swift` (a folder `…Tests/` counts already); tests
  `func test…(`; mark `@Test`, also with arguments that have brackets.
- [ ] Silences: `XCTSkip`, `XCTSkipIf`, `XCTSkipUnless`, `XCTExpectFailure`, `withKnownIssue`, `.disabled()`,
  `.disabled("…")`, `.disabled(if:`, `.enabled(if:`, `swiftlint:disable`, `swift-format-ignore`, `xcmutate:disable`, and
  `skipped = "YES"` of an Xcode scheme.
- [ ] Files with rules: `.swiftlint.yml`, `.swift-format`, `*.xctestplan`, `xcmutate.y*ml`, `xcmutate.config.json`,
  `xcmutate.accepted.json`.
- [ ] No finding: `.disabled(isBusy)`, `.disabled(true)`, `@TestActor`, a moved test, a renamed file.
- [ ] Commit.

### Task 3: The documents

- [ ] RUNBOOK (languages, "no tool for them", the notes, the time, what a file in no package means), ARCHITECTURE,
  CHANGELOG, core 0.36.0. Commit.

## Known limits (recorded, not built)

- **An app (`.xcodeproj`) gets no planted bugs,** only its Swift packages do. The tests of an app do not run in the
  sandbox (MERIDIAN-280), so this needs a run outside it: a ticket of its own. Its files get the note "no Swift package
  for the file".
- A package that builds only for iOS (`import UIKit`): `swift build` fails, and the note says so.
- Linux: the tool has releases for it, not tested here. It belongs to the cloud work (MERIDIAN-142).
- A package whose only tests are in another package: "no test for the code of the package".
- Submodules and files that git ignores are not in the copy of the tool.
- Some bugs change nothing that a test can see (`return n` to `return 0` after `while n != 0`). The agent disputes them,
  as in the other languages.
