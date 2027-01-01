"""The checks of the problems outside the task that an agent reports (MERIDIAN-296)."""

import pytest

from meridian.application.development.outsidereport import (
    MOST_PROBLEMS,
    added_lines,
    sort_problems,
    take_problems,
)
from meridian.application.development.ports import NewFinding

LINES = {"a.py": [f"    line {n}" for n in range(1, 9)]}


def problem(line: int, quote: str | None = None, path: str = "a.py") -> NewFinding:
    text = f"line {line}" if quote is None else quote
    return NewFinding("coder", "pre_existing", "Wrong.", "Bad.", path, line, text)


def sort(
    *found: NewFinding, added: set[tuple[str, int]] | None = None, known: set[str] | None = None,
    left: int = MOST_PROBLEMS,
) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]:  # fmt: skip
    return sort_problems(
        found, lines=LINES, added=added or set(),
        known=known or set(), left=left, key=lambda f: str(f.quote),
    )  # fmt: skip


def test_the_problems_leave_the_report_as_findings() -> None:
    entry = {"path": "a.py", "line": 2, "quote": " x", "problem": "Wrong sum.", "effect": "Bad."}
    report = {"status": "done", "outside_problems": [entry, entry | {"problem": " \n"}]}
    assert take_problems(report) == (
        {"status": "done"},
        [NewFinding("coder", "pre_existing", "Wrong sum.", "Bad.", "a.py", 2, " x")],
    )
    assert "outside_problems" in report  # a copy


GOOD: dict[str, object] = {
    "path": "a.py", "line": 2, "quote": "x", "problem": "Wrong sum.", "effect": "Bad.",
}  # fmt: skip


@pytest.mark.parametrize(
    "bad",
    [
        "a text", None, 7, ["a.py", 2], {},
        *({k: v for k, v in GOOD.items() if k != name} for name in GOOD),
        *(GOOD | {name: value} for name in ("path", "quote", "problem", "effect")
          for value in (None, 7, ["x"], "a\0b")),
        *(GOOD | {"line": value} for value in ("12-14", "2", None, True, 2.0, 2**31, -(2**31) - 1)),
    ],
)  # fmt: skip
def test_a_malformed_entry_is_ignored_and_the_good_ones_stay(bad: object) -> None:
    _, found = take_problems({"outside_problems": [GOOD, bad, GOOD | {"line": 2**31 - 1}]})
    assert [f.line for f in found] == [2, 2**31 - 1]


@pytest.mark.parametrize("field", [None, "a text", 7, {"path": "a.py"}])
def test_a_field_that_is_no_list_has_no_problem(field: object) -> None:
    assert take_problems({"status": "done", "outside_problems": field}) == ({"status": "done"}, [])


def test_a_report_without_the_field_has_no_problem() -> None:
    assert take_problems({"answers": []}) == ({"answers": []}, [])


def test_the_added_lines_are_those_of_the_new_files() -> None:
    diff = (
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -3 +3,2 @@\n-old\n+new\n+more\n"
        "@@ -9 +9,0 @@\n-gone\n"
    )
    assert added_lines(diff) == {("a.py", 3), ("a.py", 4)}


def test_good_problems_stay_in_the_order_of_the_agent() -> None:
    found = [problem(5), problem(1), problem(3)]
    assert sort(*found) == (found, [])


def test_each_bad_problem_is_removed_with_its_own_reason() -> None:
    gone, wrong, mine, known = problem(99), problem(1, "other"), problem(2), problem(3)
    good, twice, last, over = problem(4), problem(4), problem(5), problem(6)
    kept, removed = sort(
        gone, wrong, mine, known, good, twice, last, over,
        added={("a.py", 2)}, known={"line 3"}, left=2,
    )  # fmt: skip
    assert kept == [good, last]
    assert removed == [
        (gone, "a.py:99 is not a line at the head"),
        (wrong, "the quote does not match a.py:1"),
        (mine, "the change of the run added a.py:2"),
        (known, "the run has this problem already, or the owner decided it"),
        (twice, "the report has this problem two times"),
        (over, "a run keeps at most 3 problems of its agents"),
    ]


def test_nothing_is_kept_when_no_place_is_left() -> None:
    assert sort(problem(1), left=0)[0] == []


def test_the_other_checks_see_the_corrected_line() -> None:
    mine, good = problem(7, "line 2"), problem(99, "line 3")
    kept, removed = sort(mine, good, added={("a.py", 2), ("a.py", 7)})
    assert [f.line for f in kept] == [3]
    assert [why for _, why in removed] == ["the change of the run added a.py:2"]
