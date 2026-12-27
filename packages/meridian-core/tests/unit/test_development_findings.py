from collections.abc import Sequence
from dataclasses import replace

import pytest

from meridian.application.development.findings import (
    check_quotes,
    finding_key,
    is_test,
    merge_same,
    weakened_checks,
)
from meridian.application.development.ports import PROOF_COMMAND, RED_PROOF, NewFinding


def _diff(
    path: str,
    added: Sequence[tuple[int, str]] = (),
    removed: Sequence[tuple[int, str]] = (),
    deleted: bool = False,
) -> str:
    """Text shaped as `git diff -U0 --no-renames` prints it: one hunk per changed line."""
    out = [f"diff --git a/{path} b/{path}"]
    if deleted:
        out.append("deleted file mode 100644")
    out += [
        "index 1111111..2222222 100644",
        f"--- a/{path}",
        f"+++ {'/dev/null' if deleted else 'b/' + path}",
    ]
    for n, text in removed:
        out += [f"@@ -{n} +{n - 1},0 @@", f"-{text}"]
    for n, text in added:
        out += [f"@@ -{n - 1},0 +{n} @@", f"+{text}"]
    return "\n".join(out) + "\n"


@pytest.mark.parametrize(
    "added",
    [
        "@pytest.mark.skip(reason='x')", "@pytest.mark.xfail", "pytest.skip('x')",
        "x = f()  # noqa: E501", "y = g()  # type: ignore[attr]", "// eslint-disable-next-line",
        "// @ts-ignore", "it.skip('works', () => {})", "@unittest.skip('x')",
        "subprocess.call(cmd, shell=True)  # nosemgrep", "token = 'x'  # gitleaks:allow",
    ],
)  # fmt: skip
def test_a_new_silence_is_a_finding(added: str) -> None:
    [f] = weakened_checks(_diff("src/a.py", added=[(10, added)]), {})
    assert (f.source, f.severity, f.path, f.line, f.quote) == (
        "weakened-check",
        "important",
        "src/a.py",
        10,
        added,
    )


def test_a_deleted_test_function_and_file_are_findings() -> None:
    [f] = weakened_checks(_diff("tests/test_a.py", removed=[(4, "def test_one():")]), {})
    assert f.path == "tests/test_a.py" and "test_one" in f.scenario
    [g] = weakened_checks(
        _diff("tests/test_a.py", removed=[(1, "def test_one():")], deleted=True), {}
    )
    assert g.path == "tests/test_a.py" and "deleted" in g.scenario


def test_a_test_moved_in_the_same_diff_is_not_a_finding() -> None:
    diff = _diff("tests/test_a.py", removed=[(4, "def test_one():")]) + _diff(
        "tests/test_b.py", added=[(1, "def test_one():")]
    )
    assert weakened_checks(diff, {}) == []


def test_a_lower_fail_under_is_a_finding() -> None:
    base = "[tool.coverage.report]\nfail_under = 90\n"
    head = "[tool.coverage.report]\nfail_under = 80\n"
    diff = _diff("pyproject.toml", added=[(2, "fail_under = 80")], removed=[(2, "fail_under = 90")])
    found = weakened_checks(
        diff, {("base", "pyproject.toml"): base, ("head", "pyproject.toml"): head}
    )
    assert sorted((f.line, f.quote) for f in found) == [
        (2, "fail_under = 80"),
        (2, "fail_under = 90"),
    ]
    assert all("tool.coverage.report" in f.scenario for f in found)


def test_a_dependency_change_in_pyproject_is_not_a_finding() -> None:
    head = '[project]\ndependencies = [\n  "a",\n]\n'
    diff = _diff("pyproject.toml", added=[(3, '  "a",')])
    assert weakened_checks(diff, {("head", "pyproject.toml"): head}) == []


def test_any_change_under_workflows_or_to_claude_md_is_a_finding() -> None:
    for path in (".github/workflows/ci.yml", "CLAUDE.md", "docs/AGENTS.md", ".gitleaks.toml",
                 "sub/.gitleaksignore", ".semgrepignore"):  # fmt: skip
        [f] = weakened_checks(_diff(path, added=[(2, "x")]), {})
        assert f.path == path and f.severity == "important"


def test_a_line_that_was_already_silenced_is_not_new() -> None:
    assert weakened_checks(_diff("src/a.py", removed=[(3, "x = f()  # noqa")]), {}) == []


def test_the_quote_check_drops_a_wrong_path_line_or_quote() -> None:
    lines = {("a.py", 3): "    return x\r"}
    kept, dropped = check_quotes(
        [
            NewFinding("reviewer", "important", "s", path="a.py", line=3, quote="return x"),
            NewFinding("reviewer", "important", "s", path="gone.py", line=1, quote="x"),
            NewFinding("reviewer", "important", "s", path="a.py", line=99, quote="x"),
            NewFinding("reviewer", "important", "s", path="a.py", line=3, quote="return y"),
            NewFinding("reviewer", "important", "spec gap"),
        ],
        lambda p, n: lines.get((p, n)),
    )
    assert len(kept) == 2 and [r for _, r in dropped] == [
        "gone.py:1 is not a line at the head",
        "a.py:99 is not a line at the head",
        "the quote does not match a.py:3",
    ]


def test_merge_same_keeps_one_per_place_and_source_class() -> None:
    a = NewFinding("reviewer:x", "important", "s1", why="w1", path="a.py", line=1)
    b = NewFinding("reviewer:y", "nit", "s2", why="w2", path="a.py", line=1)
    c = NewFinding("weakened-check", "important", "s3", path="a.py", line=1)
    [m1, m2] = merge_same([a, b, c])
    assert m1.scenario == "s1" and m1.why == "w1\nw2" and m2 is c


@pytest.mark.parametrize("why", ["w2", ""])
def test_the_kept_duplicate_takes_the_proof(why: str) -> None:
    first = NewFinding(
        "reviewer", "nit", "s1", why="w1", path="a.py", line=1, detail={"proof_refused": "no run 2"}
    )
    proven = replace(first, severity="important", scenario="s2", why=why, detail={"proof": "P2"})
    third = replace(proven, detail={"proof": "P3"})
    [m] = merge_same([first, proven, third])
    assert (m.severity, m.scenario, m.detail) == ("nit", "s1", {"proof": "P2"})
    [own] = merge_same([third, proven])
    assert own.detail == {"proof": "P3"}
    [plain] = merge_same([first, replace(first, detail={})])
    assert plain.detail == {"proof_refused": "no run 2"}


def test_a_quote_that_is_only_part_of_the_line_is_dropped() -> None:
    f = NewFinding("reviewer", "important", "s", path="a.py", line=1, quote="x")
    kept, dropped = check_quotes([f], lambda p, n: "    y = x + 1")
    assert kept == [] and len(dropped) == 1


def test_merge_same_keeps_findings_without_a_place() -> None:
    a = NewFinding("reviewer", "important", "gap one")
    b = NewFinding("reviewer", "nit", "gap two")
    assert merge_same([a, b]) == [a, b]


def test_a_form_feed_in_a_line_does_not_move_the_line_numbers() -> None:
    # str.splitlines() also splits at \x0c (and \x85, \u2028, a lone \r); git does not
    diff = (
        "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n"
        "@@ -0,0 +1,2 @@\n+s = '\x0c+'\n+y = 1  # noqa\n"
    )
    [f] = weakened_checks(diff, {})
    assert (f.line, f.quote) == (2, "y = 1  # noqa")
    head = "a = 1\x0c\n[tool.ruff]\n"
    [g] = weakened_checks(
        _diff("pyproject.toml", added=[(2, "[tool.ruff]")]), {("head", "pyproject.toml"): head}
    )
    assert g.line == 2 and "in [tool.ruff]" in g.scenario


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/test/java/a/RefundTest.java", True),
        ("lib/RefundTest.kt", True),
        ("refund/cap_test.go", True),
        ("spec/cap_spec.rb", True),
        ("src/__snapshots__/Foo.test.tsx.snap", True),
        ("tests/helper.py", True),
        *(
            (f"src/use.{kind}.{x}", True)
            for kind in ("test", "spec")
            for x in ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")
        ),
        ("src/use.test.json", False),
        ("src/contest.mjs", False),
        ("src/contest.py", False),
        ("src/latest/a.py", False),
        ("app/Testing.java", False),
    ],
)
def test_is_test_knows_the_test_files_of_each_language(path: str, expected: bool) -> None:
    assert is_test(path) is expected


@pytest.mark.parametrize("source", [RED_PROOF, PROOF_COMMAND])
def test_a_red_proof_finding_is_known_by_its_test_not_by_its_text(source: str) -> None:
    def key(text: str, **detail: str) -> tuple[object, ...]:
        test = {"scenario": "SC-1", "name": "test_a", "command": text} | detail
        return finding_key(NewFinding(source, "important", text, path="tests/a.py", detail=test))

    assert key("the command `pytst` fails") == key("the command `pytest` fails")
    assert key("x") != key("x", scenario="SC-2") and key("x") != key("x", name="test_b")
