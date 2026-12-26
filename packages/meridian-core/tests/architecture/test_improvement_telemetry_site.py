"""Only `telemetry.py` of the improvement knows of spans (MERIDIAN-259): the logic does not."""

import ast
from pathlib import Path

FOLDER = Path(__file__).parents[2] / "src/meridian/application/improvement"
#: What makes a span or a metric; `assistants.run_scope` is the door to it.
TELEMETRY = (
    "opentelemetry",
    "meridian.application.assistants.agent_span",
    "meridian.application.assistants.review_score",
    "meridian.application.assistants.run_metrics",
    "meridian.application.assistants.run_scope",
)
OWN = "meridian.application.improvement.telemetry"


def imports(source: str) -> set[str]:
    nodes = list(ast.walk(ast.parse(source)))
    names = {alias.name for n in nodes if isinstance(n, ast.Import) for alias in n.names}
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            names |= {str(node.module), *(f"{node.module}.{alias.name}" for alias in node.names)}
    return names


def knows(source: str, modules: tuple[str, ...]) -> bool:
    return any(name == m or name.startswith(f"{m}.") for name in imports(source) for m in modules)


def test_the_check_finds_each_form_of_the_import() -> None:
    for source in (
        "from opentelemetry import trace",
        "import opentelemetry.trace as t",
        "def f():\n  from meridian.application.assistants import run_scope",
        "from meridian.application.assistants.run_scope import current_run",
    ):
        assert knows(source, TELEMETRY), source
    assert not knows("from meridian.application.assistants import engine", TELEMETRY)


def test_only_the_telemetry_module_knows_of_spans() -> None:
    found = {p.name for p in FOLDER.glob("*.py") if knows(p.read_text("utf-8"), TELEMETRY)}
    assert found == {"telemetry.py"}


def test_only_the_service_uses_the_telemetry_module() -> None:
    found = {p.name for p in FOLDER.glob("*.py") if knows(p.read_text("utf-8"), (OWN,))}
    assert found == {"improvements.py"}
