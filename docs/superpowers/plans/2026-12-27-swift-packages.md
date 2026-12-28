# Swift Packages Implementation Plan (MERIDIAN-278)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** a run builds and tests a repo with Swift packages in the sandbox. The owner can switch off, on the settings page,
the one permission that this needs.

**Architecture:** the environment of a run gets the cache folders of Swift. On macOS a repo with a `Package.swift` gets one
more permission: its commands can write in the temp folder of the account that runs `meridian serve`. A switch in
`[development]`, on by default, controls it. Meridian's own sandbox files move out of that temp folder.

**Scope:** Swift packages only. Apps for iPhone and Mac are MERIDIAN-280. Planted bugs and silenced tests are MERIDIAN-279.

## Global Constraints

- The owner's ruling (2026-12-27): "A setting that can be switched from the panel, and default is enabled".
- The permission is only for macOS, only for a repo with a `Package.swift` in the **base commit**, and only with the switch on.
  A file that the agent commits never counts.
- No new field in Tradewind: `writable` is there already.
- No CI test starts Swift. The live tests run with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## Facts, tested on 2026-12-27 (macOS, Swift 6.4.4, Xcode 27.3, `srt` 0.0.83)

1. Swift saves a file in two steps: a temporary file in the temp folder of the user (`/private/var/folders/.../T`), then a move.
   It ignores `TMPDIR`. The sandbox refuses the folder, and the build stops with "unable to write manifest".
2. A permission for a part of that folder is not sufficient (five patterns tried). `--build-system native` also fails.
3. With the folder writable, `swift test --disable-sandbox` passes: XCTest and Swift Testing, with a dependency from GitHub.
4. `--disable-sandbox` is necessary: Swift starts a sandbox of its own, and macOS refuses a sandbox in a sandbox.
5. `SWIFTPM_BUILD_DIR` must be in the cache folder, not in the clone: `srt` never permits a write to `.git/hooks`, and Swift puts
   clones of the dependencies in the build folder.
6. One `SWIFTPM_BUILD_DIR` works for two packages in one repo, also when both have the same name (four runs, 22 s).
7. The host is `github.com`, which is in the default list.
8. `os.confstr(65537)` (`_CS_DARWIN_USER_TEMP_DIR`) gives the folder in Python. It has a link in it: use the real path.

## A security point that this plan must close

Meridian puts the sandbox settings of each step, and the report of gitleaks, in new folders of `tempfile`. On macOS these are
in the same temp folder. The rule in the code is "outside every folder that `srt` lets a check write". With the new permission,
a Swift run could change the sandbox settings of a different step. So these folders move to `<work_dir>/own/`, which no run can write.

## Tasks

### Task 1: the sandbox

- [ ] First, with the real Claude Code session (not only `srt`): the temp folder in `writable`, and `swift test --disable-sandbox`
  passes. If it does not, stop and report: the plan changes.
- [ ] `Workspaces.own() -> TemporaryDirectory[str]`: a new folder in `<work_dir>/own/`, mode 0700. `gate.py` (four places),
  `basecheck.py` and `runs.py` use it. Test: no settings file and no gitleaks report is below a folder in `allowWrite`,
  for a Swift repo too.
- [ ] `Permissions.user_temp: Path | None = None`. `Workspaces.permissions(run, *, swift_temp: bool)` gives it: macOS, a
  `Package.swift` in any folder of the base commit, and `swift_temp`. Tests: each of the three missing; a `Package.swift` that only
  the agent committed; a Python, a Gradle and a C# repo get the same settings file as now.
- [ ] `srt_settings` adds it to `allowWrite`. `coding.py` adds it to `Workspace.writable`. The gate, the check on the base commit,
  the reviewers and the coding session all get it.
- [ ] `RunFolder.env`: `SWIFTPM_BUILD_DIR` and `CLANG_MODULE_CACHE_PATH` in the cache folder.
- [ ] Prompts `code-system` and `check-propose-system`: `--disable-sandbox` for `swift build`, `swift test` and `swift run`. New
  version, date and hash.
- [ ] Live tests in `test_languages_live.py`: a package with a GitHub dependency, XCTest and Swift Testing; a repo with two packages;
  with the switch off the same command fails with "unable to write manifest"; a reviewer's run (`git_read_only`) passes.

### Task 2: the switch

- [ ] `DevelopmentSettings.swift_temp_folder: bool = True`. `config.py` reads `[development] swift_temp_folder`; a value that is not
  true or false is a `ConfigError`. The callers of `permissions` take the value from the settings of their run: a save acts on the
  next run, and a run that goes keeps its own value.
- [ ] `/settings`: `development: DevelopmentBody | None` with `swift_temp_folder: bool`. `None` when the file has no `[development]`
  table. A PUT with `None`, or with no such key, changes nothing. A PUT with a value and no table is refused:
  "development is not set up in meridian.toml". Tests: default on; off is written; the other keys and the comments of the
  file stay; a save with no change writes nothing.
- [ ] The page: a section "Development" after "Agents", in its own file `DevelopmentFields.tsx`. The section is not there when
  development is not set up:

  ```
  Development
  Swift    [x] Let Swift runs write in the temp folder of this account
           Swift cannot build in the sandbox without it. A run gets only the four places that Swift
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
