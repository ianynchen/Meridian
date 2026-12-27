# Planted bugs for Go Implementation Plan (MERIDIAN-266)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** the planted-bugs step of the gate works on Go files, with Gremlins.

**Architecture:** one new adapter, `development/gremlins.py`, in the list of `planters.py`. First two small
changes of the common contract that Go and Rust need.

**Spec:** `docs/superpowers/specs/2026-12-26-test-strength-design.md` (the adapters after 240 follow it).

## Global Constraints

- Gremlins **v0.10.2**, from `go install github.com/go-gremlins/gremlins/cmd/gremlins@v0.10.2`. No local ports.
- An adapter only starts its tool and reads its report. It does not import `coding.py`.
- A report is data that the agent's tests could change: a wrong shape is `NotDone("report", ...)`, never an error.
- No CI test starts the real tool. The live test runs with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## Facts, tested with the real tool (v0.10.2) on 2026-12-27

The first build used v0.6.0. Its false results needed many workarounds, so fix round 1 moved to v0.10.2.

1. Report: `file_name` starts at the module. A bug has `status`, `line`, `original` and `mutated` (whole lines, only
   when the bug ran) and `coverage_reason`. The report comes only at the end, also when there was no bug to plant.
2. Statuses: `KILLED`, `LIVED`, `NOT COVERED`, `TIMED OUT`, `RUN TIMED OUT`, `NOT VIABLE`, `ERRORED`, `FLAKY`, `SKIPPED`.
3. The bugs run in the module itself (`go test -overlay`). `replace ../lib`, `go.work`, links, a module in a subfolder
   and a comment at the top of `go.mod` are right with no help.
4. By default only the tests of the bug's own package count. With `--coverpkg ./... -i`, those of the whole module do.
5. Red tests, code that does not compile and a module that cannot be downloaded: exit 1, no report, the text "failed to
   gather coverage". Only red tests give a line `FAIL <package> <seconds>s`.
6. The exit code in the report: 19 when the tests judged no bug, 20 when no changed file is in the run.
7. `--config /dev/null` stops the read of each `.gremlins.yaml`, which could turn the run off.
8. Generated files get bugs. A value outside a function, in a package with no test, is `NOT COVERED` with the
   `coverage_reason` "outside a function body, ...". A function in a `var` has no such reason.
9. The tests of a bug are in a process group of their own. The tool stops them on SIGTERM (exit 130, no report).
10. It needs Go 1.27. An older Go cannot fetch that in the sandbox (`storage.googleapis.com` is not permitted).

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
  `--config /dev/null`.
- [ ] Results: `KILLED`, `TIMED OUT` and `RUN TIMED OUT` caught, `LIVED` not caught, `NOT COVERED` no test, all others left out.
- [ ] `change` from `original` and `mutated`, short, as in `strykerjs.py`.
- [ ] The report counts when it is there and can be read, also with an exit code that is not 0.
- [ ] Reasons (`baseline`): red tests give "the tests fail before a bug is planted"; another "failed to gather coverage"
  gives "Go cannot download, build or test the module".
- [ ] Generated files are left out before the run.
- [ ] The dashboard and the metrics need no change (the language is an attribute): check it.
- [ ] Commit.
