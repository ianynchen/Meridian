"""`run_review` stays short (MERIDIAN-214): the set-up of its prompt and the answer to a turn
are methods of `_ReviewRuns`."""

import ast
from pathlib import Path

REVIEW = Path(__file__).parents[2] / "src/meridian/application/assistants/review.py"

#: The methods of `_ReviewRuns` that the refactoring added.
ADDED = ("_context", "_narrow", "_first_prompt", "_submit", "_note_usage")

Function = ast.FunctionDef | ast.AsyncFunctionDef


def _lines(node: Function) -> int:
    assert node.end_lineno is not None
    return node.end_lineno - node.lineno + 1


def test_run_review_and_its_steps_are_short() -> None:
    [runs] = [
        n
        for n in ast.parse(REVIEW.read_text()).body
        if isinstance(n, ast.ClassDef) and n.name == "_ReviewRuns"
    ]
    methods = {n.name: n for n in runs.body if isinstance(n, Function)}
    run_review = methods["run_review"]
    assert _lines(run_review) <= 90
    nested = [n for n in ast.walk(run_review) if isinstance(n, Function) and n is not run_review]
    steps = [*nested, *(methods[name] for name in ADDED)]
    assert {n.name: _lines(n) for n in steps if _lines(n) > 55} == {}
