"""No product code asks which ticket system is used (MERIDIAN-201).

What one system does in its own way is in its entry (`adapters/integrations/ticket_systems.py`),
so a new system needs its adapter and one entry. A comparison with a system's `kind`, a look-up by
it, a test of a name that the page shows ("GitHub acme/orders"), or an import of an adapter,
outside the entries, is such a question.

The Python check is an AST walk, so a word in a docstring or a comment cannot trip it. The portal
check reads the text literals of the TypeScript files without their comments.
"""

import ast
import re
from pathlib import Path

import pytest

from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS

REPO_ROOT = Path(__file__).parents[4]

#: The entries hold the kinds, and a migration is history.
LEFT_OUT = ("adapters/integrations/ticket_systems.py", "adapters/store/migrations/")

CHECKED = sorted(
    path
    for group in ("packages", "apps")
    for path in REPO_ROOT.glob(f"{group}/*/src/**/*.py")
    if not any(part in path.as_posix() for part in LEFT_OUT)
)

WEB = REPO_ROOT / "apps/meridian-web/src"
WEB_CHECKED = sorted(
    path
    for path in WEB.rglob("*.ts*")
    if ".test." not in path.name and "generated" not in path.relative_to(WEB).parts
)

#: The first word of a place's name on the page: "GitHub ", "Plane ".
NAMES = tuple(f"{s.place_name('a/b', None).split()[0]} " for s in TICKET_SYSTEMS.values())

#: The adapters, as `module.Class`, and their modules: only the entries import them.
ADAPTERS = frozenset(
    name
    for s in TICKET_SYSTEMS.values()
    for make in (s.tracker, s.code_host)
    if isinstance(make, type)
    for name in (make.__module__, f"{make.__module__}.{make.__qualname__}")
)

#: What holds a ticket system or its kind.
HOLDERS = frozenset({"system", "tracker", "target", "settings"})


def _called(node: ast.AST) -> str:
    """The last word of a name or an attribute: `tracker` of `self._tracker`; "" for any other."""
    if isinstance(node, ast.Attribute):
        return node.attr.lstrip("_")
    return node.id.lstrip("_") if isinstance(node, ast.Name) else ""


def _asks_the_kind(node: ast.AST) -> bool:
    """`tracker.kind`, `settings.system.kind`, or a tuple that holds one."""
    if isinstance(node, ast.Tuple | ast.List):
        return any(_asks_the_kind(e) for e in node.elts)
    return (
        isinstance(node, ast.Attribute) and node.attr == "kind" and _called(node.value) in HOLDERS
    )


def _names_a_system(node: ast.AST, named: frozenset[str] = frozenset()) -> bool:
    """Whether an expression or a pattern holds a kind: the text, or one of `named`, the names
    of the module that hold one."""
    return any(
        (isinstance(inner, ast.Constant) and inner.value in TICKET_SYSTEMS)
        or _called(inner) in named
        for inner in ast.walk(node)
        if isinstance(inner, ast.Constant | ast.Name | ast.Attribute)
    )


def _collections(tree: ast.Module) -> frozenset[str]:
    """The names in the module for a value that holds a kind."""
    return frozenset(
        _called(target)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if _names_a_system(node.value)
    )


def _looks_up(node: ast.AST, named: frozenset[str]) -> bool:
    """`{"github": …}[kind]`, `LINKS.get(kind)`, `LINKS["github"]` or `LINKS[tracker.kind]`."""
    if isinstance(node, ast.Subscript):
        table, key = node.value, node.slice
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and node.args
    ):
        table, key = node.func.value, node.args[0]
    else:
        return False
    return _names_a_system(table, named) or _names_a_system(key, named) or _asks_the_kind(key)


def _holds_a_name(node: ast.AST) -> bool:
    """Whether an expression holds a text that is or begins with the name of a system."""
    return any(
        isinstance(inner, ast.Constant)
        and isinstance(inner.value, str)
        and f"{inner.value} ".startswith(NAMES)
        for inner in ast.walk(node)
    )


def _reads_the_name(node: ast.AST) -> bool:
    """`target.startswith("GitHub ")`, also with a tuple of texts."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "startswith"
        and any(_holds_a_name(arg) for arg in node.args)
    )


def _imports_an_adapter(node: ast.AST) -> bool:
    """`from meridian.adapters.integrations.github import GitHubTracker`, in each form."""
    if isinstance(node, ast.Import):
        return any(alias.name in ADAPTERS for alias in node.names)
    return isinstance(node, ast.ImportFrom) and any(
        f"{node.module}.{alias.name}" in ADAPTERS for alias in node.names
    )


def kind_reports(source: str) -> list[str]:
    """Each line of `source` that asks which ticket system is used."""
    tree = ast.parse(source)
    named = _collections(tree)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for op, left, right in zip(node.ops, sides, sides[1:], strict=False):
                if isinstance(op, ast.Eq | ast.NotEq | ast.In | ast.NotIn) and any(
                    _asks_the_kind(side) or _names_a_system(side, named) or _holds_a_name(side)
                    for side in (left, right)
                ):
                    lines.add(node.lineno)
        elif isinstance(node, ast.Match):
            if _asks_the_kind(node.subject):
                lines.add(node.lineno)
            else:
                cases = [c.pattern for c in node.cases]
                lines |= {p.lineno for p in cases if _names_a_system(p, named)}
        elif _looks_up(node, named) or _reads_the_name(node) or _imports_an_adapter(node):
            lines.add(node.lineno)
    text = source.splitlines()
    return [f"{line}: {text[line - 1].strip()}" for line in sorted(lines)]


#: A text literal in one line (group 1, kept: it can hold "/*" or "//"), or a comment.
_COMMENT = re.compile(
    r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\\n])*`)|/\*.*?\*/|(?<!:)//[^\n]*""",
    re.DOTALL,
)
_LITERAL = re.compile(rf"""["'`](?:{"|".join(NAMES)})|(["'`])(?:{"|".join(TICKET_SYSTEMS)})\1""")


def web_reports(source: str) -> list[str]:
    """Each line of a portal file with a text literal that names a ticket system."""
    bare = _COMMENT.sub(lambda m: m[1] or "\n" * m[0].count("\n"), source)
    return [
        f"{n}: {line.strip()}"
        for n, line in enumerate(bare.splitlines(), 1)
        if _LITERAL.search(line)
    ]


def test_no_product_code_asks_which_ticket_system_is_used() -> None:
    assert len(ADAPTERS) == 6  # three adapters: a class each, so the import check sees them
    assert any(path.name == "readiness.py" for path in CHECKED)  # the paths are right
    assert any(path.name == "serve.py" for path in CHECKED)
    found = {
        path.relative_to(REPO_ROOT).as_posix(): reports
        for path in CHECKED
        if (reports := kind_reports(path.read_text(encoding="utf-8")))
    }
    assert not found, f"give the entry of the ticket system a field: {found}"


def test_the_portal_does_not_ask_which_ticket_system_is_used() -> None:
    assert any(path.name == "tickets.ts" for path in WEB_CHECKED)  # the paths are right
    assert any(path.suffix == ".tsx" for path in WEB_CHECKED)
    found = {
        path.relative_to(REPO_ROOT).as_posix(): reports
        for path in WEB_CHECKED
        if (reports := web_reports(path.read_text(encoding="utf-8")))
    }
    assert not found, f"let the API give the text: {found}"


@pytest.mark.parametrize(
    "source",
    [
        # the checks that were in the code before MERIDIAN-201
        'if tracker.kind == "github": ...',
        'if kind not in ("plane", "github"): ...',
        'kind = GitHubTracker if target.kind == "github" else PlaneTracker',
        'if tracker is None or tracker.kind != "github": ...',
        'if self._trackers[host].kind == "github": ...',
        'hosts = {h: GitHubPulls(t, client) for h, t in trackers.items() if t.kind == "github"}',
        'url = "https://api.github.com" if kind == "github" else "https://api.plane.so"',
        # other forms
        'x = {"github": 1}[tracker.kind]',
        'x = {"github": 1}.get(kind)',
        'LINKS = {"github": 1}\nx = LINKS[kind]',
        'KINDS = ("plane", "github")\nif kind in KINDS: ...',
        'x = TICKET_SYSTEMS["github"]',
        "x = LINKS[settings.system.kind]",
        'match kind:\n    case "plane": ...',
        "match tracker.kind:\n    case GITHUB: ...",
        "if settings.system.kind == other: ...",
        "if self._tracker.kind != other: ...",
        'if t.target.startswith("GitHub "): ...',
        'if name.startswith(("GitHub ", "Plane ")): ...',
        'if "GitHub " in ticket.target: ...',
        'if t.target.split()[0] == "GitHub": ...',
        'def f(kind):\n    links = {"github": 1}\n    return links[kind]',
        "from meridian.adapters.integrations.github import GitHubTracker",
        "from meridian.adapters.integrations import plane",
        "import meridian.adapters.integrations.github_pulls",
    ],
)
def test_the_checker_reports_a_question_about_the_system(source: str) -> None:
    assert len(kind_reports(source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        'if ".github" in path: ...',
        'with_retry("GitHub", token, call)',
        'if section.kind == "list": ...',
        'if host == "github.com": ...',
        'if url.startswith("git@"): ...',
        "system = TICKET_SYSTEMS.get(kind)",
        "if host in trackers: ...",
        "from meridian.adapters.integrations.ticket_systems import tracker_factory",
        "from meridian.adapters.integrations.github import API_VERSION",
        'match section.kind:\n    case "list": ...',
        '"""Asks `tracker.kind == "github"`."""  # kind == "github"',
    ],
)
def test_the_checker_permits_what_is_no_question_about_the_system(source: str) -> None:
    assert kind_reports(source) == []


@pytest.mark.parametrize(
    "source",
    [
        'const github = t.target.startsWith("GitHub ");',
        'if (kind === "plane") return 1;',
        "const name = `Plane ${t.number}`;",
        "const help = 'GitHub issues';",
        'const url = "https://x"; const kind = "github";',
        '<a>http://x</a>{kind === "github"}',
        'const types = "image/*"; const kind = "github"; const end = "*/";',
    ],
)
def test_the_portal_checker_reports_a_literal_of_a_system(source: str) -> None:
    assert web_reports(f"/* one\n two */\n{source}") == [f"3: {source}"]


@pytest.mark.parametrize(
    "source",
    [
        'label: string; // "acme/orders#41", "Plane BILL-7"',
        '/** "GitHub acme/orders"\n * or "github" */',
        'const url = "https://github.com/acme";',
        'const path = ".github/workflows";',
        'const text = "Merge on GitHub";',
        'const word = "planes";',
        """const a = 1; // don't use "github"\nconst b = 'x';""",
    ],
)
def test_the_portal_checker_permits_other_text(source: str) -> None:
    assert web_reports(source) == []
