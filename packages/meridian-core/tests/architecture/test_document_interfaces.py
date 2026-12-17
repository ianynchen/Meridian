"""Development and tickets state what they need of the documents (MERIDIAN-197): no module of
theirs names `AuthoringService`, and each package calls exactly the methods of its `Protocol`.

The check is an AST walk. The object is `self._documents`, or `documents` in a parameter. A call
through another name is not seen here: mypy refuses a method that the `Protocol` does not have.
"""

import ast
from collections.abc import Sequence
from pathlib import Path

import pytest

APPLICATION = Path(__file__).parents[2] / "src/meridian/application"
INTERFACES = {"development": "DevelopmentDocuments", "tickets": "TicketDocuments"}


def names_service(source: str) -> bool:
    """An import, a name, an attribute or a quoted annotation with `AuthoringService`."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id == "AuthoringService":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "AuthoringService":
            return True
        if isinstance(node, ast.alias) and node.name.split(".")[-1] == "AuthoringService":
            return True
        for note in (getattr(node, "annotation", None), getattr(node, "returns", None)):
            if isinstance(note, ast.Constant) and "AuthoringService" in str(note.value):
                return True
    return False


def calls(source: str) -> set[str]:
    """Each `<name>` of `self._documents.<name>` and `documents.<name>`."""
    return {
        node.attr
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Attribute)
        and (
            (isinstance(node.value, ast.Attribute) and node.value.attr == "_documents")
            or (isinstance(node.value, ast.Name) and node.value.id == "documents")
        )
    }


def methods(ports: str, protocol: str) -> set[str]:
    found = next(
        n for n in ast.parse(ports).body if isinstance(n, ast.ClassDef) and n.name == protocol
    )
    return {n.name for n in found.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}


def mismatches(sources: Sequence[str], declared: set[str]) -> list[str]:
    used = set().union(*(calls(source) for source in sources))
    return [f"{name} is called and not in the Protocol" for name in sorted(used - declared)] + [
        f"{name} is in the Protocol and not called" for name in sorted(declared - used)
    ]


def _sources(package: str) -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((APPLICATION / package).rglob("*.py"))
    }


@pytest.mark.parametrize("package", INTERFACES)
def test_no_module_names_authoring_service(package: str) -> None:
    assert [name for name, source in _sources(package).items() if names_service(source)] == []


@pytest.mark.parametrize("package", INTERFACES)
def test_protocol_is_what_the_package_calls(package: str) -> None:
    sources = _sources(package)
    declared = methods(sources["ports.py"], INTERFACES[package])
    assert mismatches(list(sources.values()), declared) == []


@pytest.mark.parametrize(
    "example",
    [
        "from meridian.application.authoring import AuthoringService",
        "from meridian.application.authoring import AuthoringService as Documents",
        "def f(documents: authoring.AuthoringService): ...",
        'def f(documents: "AuthoringService"): ...',
        'def f() -> "AuthoringService | None": ...',
        "x = authoring.AuthoringService",
    ],
)
def test_the_name_is_reported(example: str) -> None:
    assert names_service(example)


def test_a_docstring_is_not_the_name() -> None:
    assert not names_service('"""`serve` gives an AuthoringService."""')


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("self._documents.a()\nself._documents.b()", ["b is called and not in the Protocol"]),
        ("documents.a()\ndocuments.b", ["b is called and not in the Protocol"]),
        ("self._documents", ["a is in the Protocol and not called"]),
    ],
)
def test_a_mismatch_is_reported(source: str, expected: list[str]) -> None:
    assert mismatches([source], {"a"}) == expected
