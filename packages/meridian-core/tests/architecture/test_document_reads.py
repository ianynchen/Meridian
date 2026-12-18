"""`DocumentReads` only reads: each method of the store that it calls has `@cached_read`, the mark
of a read (MERIDIAN-197, MERIDIAN-128).

The check is an AST walk.
"""

import ast
from pathlib import Path

import pytest

SOURCE = Path(__file__).parents[2] / "src/meridian"
STORE = SOURCE / "adapters/store/store.py"
READS = SOURCE / "application/authoring/reads.py"

type Function = ast.FunctionDef | ast.AsyncFunctionDef


def _methods(tree: ast.Module, class_name: str) -> dict[str, Function]:
    found = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    return {n.name: n for n in found.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}


def _cached_reads() -> set[str]:
    methods = _methods(ast.parse(STORE.read_text(encoding="utf-8")), "MeridianStore")
    return {
        name
        for name, method in methods.items()
        if any(isinstance(d, ast.Name) and d.id == "cached_read" for d in method.decorator_list)
    }


def _is_self(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "self"


def store_calls(source: str) -> list[tuple[str, str]]:
    """(method of `DocumentReads`, store method) of each `self._store.<name>`."""
    return [
        (name, node.attr)
        for name, method in _methods(ast.parse(source), "DocumentReads").items()
        for node in ast.walk(method)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "_store"
        and _is_self(node.value.value)
    ]


def reports(source: str, reads: set[str]) -> list[str]:
    """Each use in `DocumentReads` that can write, or that the check cannot follow."""
    found = [
        f"{method} calls the store's {name}, which has no @cached_read"
        for method, name in store_calls(source)
        if name not in reads
    ]
    methods = _methods(ast.parse(source), "DocumentReads")
    for method_name, method in methods.items():
        nodes = list(ast.walk(method))
        followed = {id(n.value) for n in nodes if isinstance(n, ast.Attribute)}
        for node in nodes:
            if not (isinstance(node, ast.Attribute) and _is_self(node.value)):
                continue
            if node.attr == "_store":
                # `__init__` sets it; anywhere else it is only the owner of a called method.
                if id(node) not in followed and method_name != "__init__":
                    found.append(f"{method_name} passes self._store on")
            elif node.attr not in methods:
                found.append(f"{method_name} uses self.{node.attr}, not its own method or _store")
    return found


def test_document_reads_only_reads() -> None:
    source = READS.read_text(encoding="utf-8")
    assert store_calls(source)
    assert reports(source, _cached_reads()) == []


def _class(body: str) -> str:
    return f"class DocumentReads:\n    async def a(self):\n        {body}\n"


@pytest.mark.parametrize(
    "body",
    [
        "await self._store.save_revision(1)",
        "store = self._store",
        "await self._declaration.load()",
        "await self.save(1)",
    ],
)
def test_the_checker_reports_a_wrong_use(body: str) -> None:
    assert len(reports(_class(body), {"queue"})) == 1


def test_the_checker_names_both_methods() -> None:
    assert reports(_class("await self._store.save_revision(1)"), set()) == [
        "a calls the store's save_revision, which has no @cached_read"
    ]


def test_the_checker_permits_a_read() -> None:
    assert reports(_class("await self._store.queue(1); await self.a()"), {"queue"}) == []
