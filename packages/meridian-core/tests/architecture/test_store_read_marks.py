"""Each public method of `MeridianStore` that only reads is a cached read with no transaction, and
each one that writes is a transaction with no cache (MERIDIAN-128).

The check is an AST walk. The text of a method is its own source and the source of each private
method, module function and module constant that it uses.
"""

import ast
import re
from collections.abc import Mapping
from pathlib import Path

import pytest

STORE = Path(__file__).parents[2] / "src/meridian/adapters/store/store.py"

#: The methods that are neither, each with its reason.
EXCEPTIONS = {
    "apply_migrations": "yoyo opens its own connections",
    "aclose": "closes the pool and sends no query",
    "lock_development": "a session lock needs its own connection, out of the pool",
}

WRITES = re.compile(
    r"\b(INSERT|UPDATE|DELETE|TRUNCATE|FOR UPDATE|FOR SHARE|LOCK TABLE)\b|\bpg_advisory"
)

type Function = ast.FunctionDef | ast.AsyncFunctionDef


def _functions(body: list[ast.stmt]) -> dict[str, Function]:
    return {n.name: n for n in body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}


def _constants(body: list[ast.stmt]) -> dict[str, ast.expr]:
    """The value of each name that the module assigns."""
    return {
        target.id: node.value
        for node in body
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    }


def _store_methods(tree: ast.Module) -> dict[str, Function]:
    store = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MeridianStore")
    return _functions(store.body)


def _of_self(node: ast.AST) -> str | None:
    """`queue` of `self.queue`; None for any other expression."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.attr if node.value.id == "self" else None
    return None


def _text(
    function: Function, methods: dict[str, Function], module: Mapping[str, ast.AST]
) -> list[ast.AST]:
    """The nodes of `function`, and of each private method and module name that it uses."""
    nodes: list[ast.AST] = []
    seen: set[int] = set()
    waiting: list[ast.AST] = [function]
    while waiting:
        present = waiting.pop()
        if id(present) in seen:
            continue
        seen.add(id(present))
        for node in ast.walk(present):
            nodes.append(node)
            name = _of_self(node)
            if name is not None and name.startswith("_") and name in methods:
                waiting.append(methods[name])
            elif isinstance(node, ast.Name) and node.id in module:
                waiting.append(module[node.id])
    return nodes


def read_reports(source: str) -> list[str]:
    """Each public async method that has not the connection and the mark of its kind."""
    tree = ast.parse(source)
    methods = _store_methods(tree)
    module = _functions(tree.body) | _constants(tree.body)
    reports = []
    for name, method in methods.items():
        if (
            name.startswith("_")
            or name in EXCEPTIONS
            or not isinstance(method, ast.AsyncFunctionDef)
        ):
            continue
        nodes = _text(method, methods, module)
        writes = any(
            isinstance(n, ast.Constant) and isinstance(n.value, str) and WRITES.search(n.value)
            for n in nodes
        )
        used = {_of_self(n) for n in nodes} & {"_tx", "_read"}
        cached = any(
            isinstance(d, ast.Name) and d.id == "cached_read" for d in method.decorator_list
        )
        if writes and (used != {"_tx"} or cached):
            reports.append(f"{name} writes: use _tx, with no @cached_read")
        if not writes and (used != {"_read"} or not cached):
            reports.append(f"{name} only reads: use _read, with @cached_read")
    return reports


def test_each_method_of_the_store_has_the_connection_of_its_kind() -> None:
    source = STORE.read_text(encoding="utf-8")
    assert _store_methods(ast.parse(source)).keys() >= EXCEPTIONS.keys()
    assert read_reports(source) == []


def _class(body: str) -> str:
    return f"def _due():\n    return 'x'\n\nclass MeridianStore:\n{body}"


_READ = "        async with self._read() as conn: await conn.execute('SELECT 1')\n"
_READ_TX = "        async with self._tx() as conn: await conn.execute('SELECT 1')\n"


@pytest.mark.parametrize(
    "body",
    [
        f"    @cached_read\n    async def a(self):\n{_READ_TX}",  # a read on `_tx`
        (
            "    async def a(self):\n"  # a write on `_read`
            "        async with self._read() as conn: await conn.execute('DELETE FROM x')\n"
        ),
        (
            "    @cached_read\n    async def a(self):\n"  # a write through a helper
            "        async with self._read() as conn: await self._b(conn)\n"
            "    async def _b(self, conn): await self._c(conn)\n"
            "    async def _c(self, conn): await conn.execute(f'UPDATE {x}')\n"
        ),
        f"    async def a(self):\n{_READ}",  # a read with no decorator
        (
            "    @cached_read\n    async def a(self):\n"  # a row lock
            "        async with self._read() as conn: await conn.execute('SELECT 1 FOR SHARE')\n"
        ),
        (
            "    @cached_read\n    async def a(self):\n"  # a table lock
            "        async with self._read() as conn: await conn.execute('LOCK TABLE x')\n"
        ),
        (
            "    @cached_read\n    async def a(self):\n"  # an advisory lock
            "        async with self._read() as conn:\n"
            "            await conn.execute('SELECT pg_advisory_xact_lock(1)')\n"
        ),
        (
            "    @cached_read\n    async def a(self):\n"  # a write with the decorator
            "        async with self._tx() as conn: await conn.execute('INSERT INTO x')\n"
        ),
    ],
)
def test_the_checker_reports_a_wrong_method(body: str) -> None:
    assert len(read_reports(_class(body))) == 1


def test_the_checker_reads_the_module_functions() -> None:
    body = f"    @cached_read\n    async def a(self):\n        _due()\n{_READ}"
    assert read_reports(_class(body)) == []
    assert len(read_reports(_class(body).replace("'x'", "'DELETE FROM x'"))) == 1


def test_the_checker_reads_the_module_constants() -> None:
    body = (
        "    @cached_read\n    async def a(self):\n"
        "        async with self._read() as conn: await conn.execute(f'SELECT 1 {_FROM}')\n"
    )
    assert read_reports(f"_FROM = 'FROM x'\n{_class(body)}") == []
    assert len(read_reports(f"_FROM = 'FROM x FOR UPDATE'\n{_class(body)}")) == 1
    assert len(read_reports(f"{_class(body)}\n_FROM: str = 'FROM x FOR UPDATE'\n")) == 1


def test_the_checker_does_not_follow_a_public_method() -> None:
    body = (
        "    async def a(self):\n"
        "        async with self._tx() as conn: await conn.execute('INSERT INTO x')\n"
        f"    @cached_read\n    async def b(self):\n        self.a\n{_READ}"
    )
    assert read_reports(_class(body)) == []


@pytest.mark.parametrize(
    "body",
    [
        f"    @cached_read\n    async def a(self):\n{_READ}",
        (
            "    async def a(self): await self._set()\n"
            "    async def _set(self):\n"
            "        async with self._tx() as conn: await conn.execute('UPDATE x')\n"
        ),
        "    async def aclose(self): await self._pool.close()\n",
        "    def pool(self): return self._pool\n",
    ],
)
def test_the_checker_permits_a_right_method(body: str) -> None:
    assert read_reports(_class(body)) == []
