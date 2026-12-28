# Swift Packages Implementation Plan (MERIDIAN-278)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** a run builds and tests a repo with Swift packages in the sandbox. The owner can switch off, on the settings page,
the one permission that this needs.

**Architecture:** the environment of a run gets the cache folders of Swift. On macOS a repo with a `Package.swift` gets one
more permission: its sandboxed commands can write five names in the temp folder of the account that runs `meridian serve`. A
switch in `[development]`, on by default, controls it.

**Changed during the build (2026-12-28):** the approved plan opened the whole temp folder. The reviews found three ways out of the
sandbox with it. So the permission is now only the names that Swift writes, and only for commands in the sandbox. For this
Tradewind has a new general field, `BuiltinTools.sandbox_writable`. Meridian's own files do not have to move.

**Scope:** Swift packages only. Apps for iPhone and Mac are MERIDIAN-280. Planted bugs and silenced tests are MERIDIAN-279.

## Global Constraints

- The owner's ruling (2026-12-27): "A setting that can be switched from the panel, and default is enabled".
- The permission is only for macOS, only for a repo with a `Package.swift` in the **base commit**, and only with the switch on.
  A file that the agent commits never counts.
- Tradewind has no word of Meridian or Swift in it: its new field `sandbox_writable` is general.
- No CI test starts Swift. The live tests run with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## Facts, tested on 2026-12-27 (macOS, Swift 6.4.4, Xcode 27.3, `srt` 0.0.83)

1. Swift saves a file in two steps: a temporary file in the temp folder of the user (`/private/var/folders/.../T`), then a move.
   It ignores `TMPDIR`. The sandbox refuses the folder, and the build stops with "unable to write manifest".
2. A trace of the file events shows the names that Swift writes there: `swbuild.tmp.*`, `TemporaryDirectory.*`,
   `swift-generated-sources`, `TemporaryItems` and, for a release build, `dsymutil-*`. A permission for these is sufficient. A pattern
   needs `X.*` and also `X.*/**/*` for the subfolders. `--build-system native` fails.
3. With these names writable, `swift test --disable-sandbox` passes: XCTest and Swift Testing, with a dependency from GitHub.
4. `--disable-sandbox` is necessary: Swift starts a sandbox of its own, and macOS refuses a sandbox in a sandbox.
5. `SWIFTPM_BUILD_DIR` must be in the cache folder, not in the clone: `srt` never permits a write to `.git/hooks`, and Swift puts
   clones of the dependencies in the build folder.
6. One `SWIFTPM_BUILD_DIR` works for two packages in one repo, also when both have the same name (four runs, 22 s).
7. The host is `github.com`, which is in the default list.
8. `os.confstr(65537)` (`_CS_DARWIN_USER_TEMP_DIR`) gives the folder in Python. It has a link in it: use the real path.

## Security: why not the whole folder

- `xcrun_db` is there: the path of the program that `git`, `clang` and `python3` of macOS start.
- `srt` has its proxy socket there. A command could replace it with a link and reach a socket outside the sandbox.
- The Write and Edit tools do not run in the sandbox, and their check follows links. So the names are open only for commands.
- Left (MERIDIAN-282, low probability): Swift outside the sandbox starts programs from `TemporaryDirectory.*`.

## Tasks

### Task 1: the sandbox

- [ ] First, with the real Claude Code session (not only `srt`): the names writable, and `swift test --disable-sandbox`
  passes. If it does not, stop and report: the plan changes.
- [ ] `Permissions.swift_temp`: the patterns. `Workspaces.permissions(run, *, swift_temp: bool)` gives it: macOS, a
  `Package.swift` in any folder of the base commit, and the switch. Tests: each of the three missing; a `Package.swift` that only
  the agent committed; a Python, a Gradle and a C# repo get the same settings file as now; no socket, no `xcrun_db` and no file of the
  gate matches a pattern.
- [ ] `srt_settings` adds it to `allowWrite`. `coding.py` gives it as `Workspace.sandbox_writable`. The gate, the check on the base commit,
  the reviewers and the coding session all get it.
- [ ] `RunFolder.env`: `SWIFTPM_BUILD_DIR` and `CLANG_MODULE_CACHE_PATH` in the cache folder.
- [ ] Prompts `code-system` and `check-propose-system`: `--disable-sandbox` for `swift build`, `swift test` and `swift run`. New
  version, date and hash.
- [ ] Live tests in `test_languages_live.py`: a package with a GitHub dependency, XCTest and Swift Testing; a repo with two packages;
  with the switch off the same command fails with "unable to write manifest"; a reviewer's run (`git_read_only`) passes.

### Task 2: the switch

- [ ] `DevelopmentSettings.swift_temp_folder: bool = True`. `config.py` reads `[development] swift_temp_folder`; a value that is not
  true or false is a `ConfigError`. The callers of `permissions` take the value from the settings of their run: a save acts on the next step
  of a work order (coding, review with gate, step on the pull request), and a step that goes keeps its own value.
- [ ] `/settings`: `development: DevelopmentBody | None` with `swift_temp_folder: bool`. `None` when the file has no `[development]`
  table. A PUT with `None`, or with no such key, changes nothing. A PUT with a value and no table is refused:
  "development is not set up in meridian.toml". Tests: default on; off is written; the other keys and the comments of the
  file stay; a save with no change writes nothing.
- [ ] The page: a section "Development" after "Agents", in its own file `DevelopmentFields.tsx`. The section is not there when
  development is not set up:

  ```
  Development
  Swift    [x] Let Swift runs write in the temp folder of this account
           Swift cannot build in the sandbox without it. A run gets only the places that Swift
           uses there, but other programs can also keep temporary files in them. Only on macOS, and
           only for a repo with a Package.swift file.
  ```

- [ ] `impeccable`, unit tests, and a look at the rendered page: switch on, switch off, saved, and no development.

### Task 3: documents and the pull request

- [ ] RUNBOOK (the set-up table, the languages, "What the agent cannot do", the check command, known limits), ARCHITECTURE,
  the example `meridian.toml` in the RUNBOOK, CHANGELOG, versions of core, API, CLI and web.
- [ ] Independent review, the full local gate, the live tests, one pull request.

## Known limits (recorded, not built)

- Packages from a private repo or from a host that is not in `allowed_domains`. Packages that build only for iOS (MERIDIAN-280).
- Linux: not tested. It needs no permission, because Swift there does not use that folder (expected from the source).
