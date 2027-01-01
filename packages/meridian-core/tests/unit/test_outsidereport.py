"""The checks of the problems outside the task that an agent reports (MERIDIAN-296)."""

from meridian.application.development.outsidereport import (
    MOST_PROBLEMS,
    added_lines,
    sort_problems,
    take_problems,
)
from meridian.application.development.ports import NewFinding

LINES = {("a.py", n): f"    line {n}" for n in range(1, 9)}


def problem(line: int, quote: str | None = None, path: str = "a.py") -> NewFinding:
    text = f"line {line}" if quote is None else quote
    return NewFinding("coder", "pre_existing", "Wrong.", "Bad.", path, line, text)


def sort(
    *found: NewFinding, added: set[tuple[str, int]] | None = None, known: set[str] | None = None,
    left: int = MOST_PROBLEMS,
) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]:  # fmt: skip
    return sort_problems(
        found, line_at=lambda path, n: LINES.get((path, n)), added=added or set(),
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
