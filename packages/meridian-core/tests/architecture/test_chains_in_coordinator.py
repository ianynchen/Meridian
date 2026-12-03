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
API_ROUTES = REPO_ROOT / "apps/meridian-api/src/meridian/adapters/api"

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


def _called_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute):
            return func.attr
        if isinstance(func, ast.Name):
            return func.id
    return None


def chain_reports(source: str, *, route: bool = False) -> list[str]:
    reports: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not route and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if "_then_" in node.name:
                reports.append(f"{node.name}: a chain function")
            for inner in ast.walk(node):
                name = _called_name(inner)
                # `start_run` is the primitive that creates one run; it is not a chain.
                if (
                    isinstance(inner, ast.Call)
                    and name
                    and name.startswith("start_")
                    and name != "start_run"
                    and _is_awaited(node, inner)
                ):
                    reports.append(f"{node.name}: awaits {name}")
                # A `start_*` (or its `_start_*` helper) or `prepare_*` schedules its own run's work; any other
                # function that schedules work is a chain.
                if name in {"schedule", "_schedule"} and not node.name.lstrip("_").startswith(
                    ("start_", "prepare_")
                ):
                    reports.append(f"{node.name}: calls {name}")
        if route and _called_name(node) in CHAIN_STARTS and _is_runner(node.func.value):  # type: ignore[attr-defined]
            reports.append(f"route calls runner.{node.func.attr}")  # type: ignore[attr-defined]
    return reports


def _is_awaited(function: ast.AST, call: ast.Call) -> bool:
    return any(isinstance(n, ast.Await) and n.value is call for n in ast.walk(function))


def test_chains_live_only_in_the_coordinator() -> None:
    found = {path.name: reports for path in CHECKED if (reports := chain_reports(path.read_text()))}
    for path in sorted(API_ROUTES.glob("*.py")):
        if reports := chain_reports(path.read_text(), route=True):
            found[path.name] = reports
    assert not found, f"chains outside the RunCoordinator: {found}"


def test_the_checker_reports_a_chain_and_a_route_on_the_runner() -> None:
    chain = (
        "class R:\n"
        "    async def _then_draft(self): ...\n"
        "    async def start_a(self):\n"
        "        await self.start_b()\n"
    )
    hidden_await = "class R:\n    async def run_x(self):\n        await self.start_y()\n"
    hidden_schedule = (
        "class R:\n    async def run_x(self):\n        self._schedule(self.run_z(1))\n"
    )
    route = "async def r(deps):\n    await deps.runner.start_review(1)\n"
    assert len(chain_reports(chain)) == 2
    assert chain_reports(hidden_await) == ["run_x: awaits start_y"]
    assert chain_reports(hidden_schedule) == ["run_x: calls _schedule"]
    assert chain_reports(route, route=True) == ["route calls runner.start_review"]
