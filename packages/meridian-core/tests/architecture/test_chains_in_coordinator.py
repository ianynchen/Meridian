"""Chains live only in the RunCoordinator (run-coordinator design, 2026-12-03).

A chain is one run that starts the next. The `RunCoordinator` owns every chain, so
that a runner swap is read in one place. The runner and the step modules prepare
and do runs; they never start the next one. A route that starts a chain calls the
coordinator, never the runner.

The check is an AST walk, so a word in a docstring or a comment cannot trip it.
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]
ASSISTANTS = REPO_ROOT / "packages/meridian-core/src/meridian/application/assistants"
DOCUMENTS_ROUTES = REPO_ROOT / "apps/meridian-api/src/meridian/adapters/api/documents.py"

#: The files that must hold no chain.
CHECKED = (
    *(
        ASSISTANTS / name
        for name in ("runner.py", "review.py", "research_run.py", "verbs.py", "revise.py")
    ),
    ASSISTANTS / "fix_loop.py",
)

#: Starts that a route must reach through the coordinator.
CHAIN_STARTS = {"start_prd", "start_research", "start_review"}


def _is_runner(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "runner") or (
        isinstance(node, ast.Attribute) and node.attr == "runner"
    )


def chain_reports(source: str, *, route: bool = False) -> list[str]:
    reports: list[str] = []
    tree = ast.parse(source)
    methods = {
        id(item) for cls in ast.walk(tree) if isinstance(cls, ast.ClassDef) for item in cls.body
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if "_then_" in node.name:
                reports.append(f"{node.name}: a chain function")
            # `start_run` is the primitive that creates one run; it is not a chain.
            if node.name.startswith("start_") and id(node) in methods:
                for inner in ast.walk(node):
                    if (
                        isinstance(inner, ast.Await)
                        and isinstance(inner.value, ast.Call)
                        and isinstance(inner.value.func, ast.Attribute)
                        and inner.value.func.attr.startswith("start_")
                        and inner.value.func.attr != "start_run"
                    ):
                        reports.append(f"{node.name}: awaits {inner.value.func.attr}")
        if (
            route
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in CHAIN_STARTS
            and _is_runner(node.func.value)
        ):
            reports.append(f"route calls runner.{node.func.attr}")
    return reports


def test_chains_live_only_in_the_coordinator() -> None:
    found = {path.name: reports for path in CHECKED if (reports := chain_reports(path.read_text()))}
    if reports := chain_reports(DOCUMENTS_ROUTES.read_text(), route=True):
        found[DOCUMENTS_ROUTES.name] = reports
    assert not found, f"chains outside the RunCoordinator: {found}"


def test_the_checker_reports_a_chain_and_a_route_on_the_runner() -> None:
    chain = (
        "class R:\n"
        "    async def _then_draft(self): ...\n"
        "    async def start_a(self):\n"
        "        await self.start_b()\n"
    )
    route = "async def r(deps):\n    await deps.runner.start_review(1)\n"
    assert len(chain_reports(chain)) == 2
    assert chain_reports(route, route=True) == ["route calls runner.start_review"]
