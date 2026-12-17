"""No product code decides on the name of an action (MERIDIAN-200, DEC-0028).

What one action does in its own way is in its entry (`assistants/actions/`), so a new action
needs no other change. A comparison of a run's `verb` with the name of an action, outside the
entries, is such a decision. A question about a past run ("was there a review after this
fix?") is about one certain action, and a new action does not change it: it uses `RunRow.is_a`.

The check is an AST walk, so a word in a docstring or a comment cannot trip it.
"""

import ast
from pathlib import Path

import pytest

from meridian.application.assistants.actions.table import ACTIONS

REPO_ROOT = Path(__file__).parents[4]

#: The entries hold the names, and a migration is history. The comparison in `RunRow.is_a` is
#: with its argument, which is no name of an action, so it needs no exception.
LEFT_OUT = ("application/assistants/actions/", "adapters/store/migrations/")

CHECKED = sorted(
    path
    for group in ("packages", "apps")
    for path in REPO_ROOT.glob(f"{group}/*/src/**/*.py")
    if not any(part in path.as_posix() for part in LEFT_OUT)
)


def _called(node: ast.AST) -> str:
    """The last word of a name or an attribute: `verb` of `run.verb`; "" for any other."""
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _asks_the_verb(node: ast.AST) -> bool:
    """`verb`, `run.verb`, or a tuple that holds one."""
    if isinstance(node, ast.Tuple | ast.List):
        return any(_asks_the_verb(e) for e in node.elts)
    return _called(node) == "verb"


def _names_an_action(node: ast.AST, named: frozenset[str] = frozenset()) -> bool:
    """Whether an expression or a pattern holds the name of an action: the text, a `*_VERB`
    constant, or one of `named`, the collections of the module that hold one."""
    return any(
        (isinstance(inner, ast.Constant) and inner.value in ACTIONS)
        or _called(inner).endswith("VERB")
        or _called(inner) in named
        for inner in ast.walk(node)
        if isinstance(inner, ast.Constant | ast.Name | ast.Attribute)
    )


def _collections(tree: ast.Module) -> frozenset[str]:
    """The module's own names for a value that holds the name of an action."""
    return frozenset(
        _called(target)
        for node in tree.body
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if _names_an_action(node.value)
    )


def name_reports(source: str) -> list[str]:
    """Each line of `source` that decides on the name of an action."""
    tree = ast.parse(source)
    named = _collections(tree)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for op, left, right in zip(node.ops, sides, sides[1:], strict=False):
                if isinstance(op, ast.Eq | ast.NotEq | ast.In | ast.NotIn) and (
                    (_asks_the_verb(left) and _names_an_action(right, named))
                    or (_asks_the_verb(right) and _names_an_action(left, named))
                ):
                    lines.add(node.lineno)
        elif isinstance(node, ast.Match) and _asks_the_verb(node.subject):
            lines |= {c.pattern.lineno for c in node.cases if _names_an_action(c.pattern, named)}
    text = source.splitlines()
    return [f"{line}: {text[line - 1].strip()}" for line in sorted(lines)]


def test_no_product_code_decides_on_the_name_of_an_action() -> None:
    assert any(path.name == "revise.py" for path in CHECKED)  # the paths are right
    found = {
        path.relative_to(REPO_ROOT).as_posix(): reports
        for path in CHECKED
        if (reports := name_reports(path.read_text(encoding="utf-8")))
    }
    assert not found, f"give the action a field or a step, or ask `RunRow.is_a`: {found}"


@pytest.mark.parametrize(
    "source",
    [
        'if run.verb == "plan": ...',
        'if verb in ("plan", FIX_VERB): ...',
        'if "plan" != verb: ...',
        "if run.verb == service.FIX_VERB: ...",
        'if (run.id, run.verb) != (wanted, "research"): ...',
        'match run.verb:\n    case "plan" | "design": ...',
        'PLANS = frozenset({"plan", "plan-fix"})\nif run.verb not in PLANS: ...',
    ],
)
def test_the_checker_reports_a_decision_on_a_name(source: str) -> None:
    assert len(name_reports(source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        'if verb != "default": ...',
        'run.is_a("review")',
        "if verb in run_names(): ...",
        "if self.verb == verb: ...",
        'if doc_type == "plan": ...',
        'start("plan")',
        'match run.verb:\n    case "default": ...',
    ],
)
def test_the_checker_permits_what_is_no_decision_on_a_name(source: str) -> None:
    assert name_reports(source) == []
