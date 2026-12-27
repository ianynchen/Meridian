# Planted bugs for Go Implementation Plan (MERIDIAN-266)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** the planted-bugs step of the gate works on Go files, with Gremlins.

**Architecture:** one new adapter, `development/gremlins.py`, in the list of `planters.py`. First two small
changes of the common contract that Go and Rust need.

**Spec:** `docs/superpowers/specs/2026-12-26-test-strength-design.md` (the adapters after 240 follow it).

## Global Constraints

- Gremlins **v0.6.0**, started with `go run github.com/go-gremlins/gremlins/cmd/gremlins@v0.6.0`. No local ports.
- An adapter only starts its tool and reads its report. It does not import `coding.py`.
- A report is data that the agent's tests could change: a wrong shape is `NotDone("report", ...)`, never an error.
- No CI test starts the real tool. The live test runs with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## Facts, tested with the real tool on 2026-12-27

1. Report: `{"files":[{"file_name":"calc/b.go","mutations":[{"type":"CONDITIONALS_BOUNDARY","status":"LIVED","line":4,"column":11}]}]}`.
   `file_name` starts at the module. There is no text of the change. The report comes only at the end.
2. Statuses: `KILLED`, `LIVED`, `NOT COVERED`, `TIMED OUT`, `NOT VIABLE`, `SKIPPED` (not in the diff).
3. With `go.mod` in a subfolder, `--diff` marks **every** bug `SKIPPED` and exits 0. The git setting
   `diff.relative=true` corrects it.
4. By default only the tests of the bug's own package count: a line that a test of another package covers is
   `NOT COVERED`. With `--coverpkg ./...` alone it is `LIVED`, which is false. With `--coverpkg ./... -i` it is correct.
5. Red tests or code that does not compile: exit 1, the text "failed to gather coverage", no report.
6. Outside a module: exit 1, "not in a Go module".
7. A `.gremlins.yaml` in the repo is read. A threshold in it can make the exit code not 0 after a good run.

## Review Focus

- A repo with two Go modules: each file goes to its own module, and one that fails does not hide the other.
- A generated file (`// Code generated ... DO NOT EDIT.`) gets no planted bugs.
- A `.gremlins.yaml` of the repo that changes the statuses, the output or a threshold.
- A changed file with an odd name (space, quote): correct shell quoting.
- The time limit in the second module: the results of the first one stay.

### Task 1: The contract for tools that do not give the text of a change

**Files:** Modify `plantedfindings.py`, `plantedbugs.py`, `cosmicray.py`, `strykerjs.py`; tests of each, and
`test_development_gate.py`, `test_development_service.py`.

**Produces:** `Bug(path: str, line: int, change: str, result: Result)`; `change` is a part of a sentence in
Markdown that the adapter makes, for example "`a <= b` was changed to `a < b`". The finding text is
"<change>, and no test failed." `Bench.base: str`, the commit before the change.

- [ ] The text of a finding for Python and JavaScript stays exactly the same as now (an existing test proves it).
- [ ] The cleaning of the text (NUL, half surrogates, hidden paths) still happens in `plantedfindings.py`, one time, and a
  backtick in the code cannot break it more than now.
- [ ] Commit.

### Task 2: The adapter

**Files:** Create `development/gremlins.py`, `tests/unit/test_gremlins.py`; modify `planters.py`, `RUNBOOK.md`
("The planted bugs"), `CHANGELOG.md`, `docs/research/coding-and-review.md` (the table), the core version (0.27.0),
the live test `test_planted_bugs_live.py` (a Go case: module in a subfolder, a test in another package).

**Produces:** `class Gremlins` with `language = "go"`; `takes`: `.go` files that are not `*_test.go`, not below `vendor/`;
`read_report(text, module) -> list[Bug]`.

- [ ] One run for each module (the nearest folder with `go.mod`; a file with none: `NotDone` text "no Go module for the
  file"). A failed module goes to `note` and `not_tried`, as in `strykerjs.py`. If all fail, raise the first.
- [ ] Command, from the module: `--diff <bench.base> --coverpkg ./... -i --output <file in bench.out>` and
  `diff.relative=true` only for this command. Check first which `GIT_CONFIG_*` variables the sandbox sets itself:
  do not overwrite them.
- [ ] Results: `KILLED` and `TIMED OUT` caught, `LIVED` not caught, `NOT COVERED` no test, all others left out.
- [ ] `change` for each type of Gremlins' default set, in plain words with the column, for example
  "the limit of the comparison at column 11 was changed (for example `<` to `<=`)". An unknown type gets a neutral text.
- [ ] The report counts when it is there and can be read, also with an exit code that is not 0.
- [ ] Reasons: "failed to gather coverage" is `NotDone("baseline", "the tests fail before a bug is planted")`.
- [ ] Generated files are left out before the run.
- [ ] The dashboard and the metrics need no change (the language is an attribute): check it.
- [ ] Commit.
