"""P-5 / DEC-0004 rule 6: exactly one place may construct an `Actor`.

Meridian authenticates the operator and builds the attesting `Actor`; the
embedded modules trust that construction absolutely, so a second construction
site is a silent forgery of provenance rather than a style problem. The rule is
not expressible in import-linter (it is about a call, not an import), which is
why ARCHITECTURE §3's table marks it "enforced by a grep-based test".

The check is an AST walk rather than a grep so that the word appearing in a
docstring, a comment or a string literal — as it does throughout this file —
cannot trip it, and so that `domain.Actor(...)` is caught alongside `Actor(...)`.

The day an `Actor` is constructed outside `identity`, this fails.
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]

#: The single attestation site. Either a module or a package is allowed, since
#: `identity` may grow past one file without the rule changing.
ALLOWED = (
    REPO_ROOT / "packages/meridian-core/src/meridian/application/identity.py",
    REPO_ROOT / "packages/meridian-core/src/meridian/application/identity",
)

CONSTRUCTED_TYPE = "Actor"

#: Modules that may parse an `Actor` from a string, and why. The decision-record
#: parser reads a record's `deciders:` into `meridian.domain.decisions.Actor`, a
#: recorded fact, not the `binnacle_core.Actor` the authoring service attests with.
PARSE_ALLOWED = (REPO_ROOT / "packages/meridian-core/src/meridian/domain/decisions.py",)


def _python_sources() -> list[Path]:
    return sorted(
        path
        for package in (REPO_ROOT / "packages").iterdir()
        for path in package.glob("src/**/*.py")
    )


def _is_allowed(path: Path) -> bool:
    return any(path == allowed or allowed in path.parents for allowed in ALLOWED)


def _constructs_actor(source: str, *, parse_allowed: bool = False) -> bool:
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else None
        )
        if name == CONSTRUCTED_TYPE:
            return True
        if name == "from_str" and not parse_allowed and isinstance(func, ast.Attribute):
            owner = func.value
            owner_name = (
                owner.id
                if isinstance(owner, ast.Name)
                else owner.attr
                if isinstance(owner, ast.Attribute)
                else None
            )
            if owner_name == CONSTRUCTED_TYPE:
                return True
    return False


def test_only_application_identity_constructs_an_actor() -> None:
    offenders = [
        path.relative_to(REPO_ROOT)
        for path in _python_sources()
        if not _is_allowed(path)
        and _constructs_actor(path.read_text(encoding="utf-8"), parse_allowed=path in PARSE_ALLOWED)
    ]
    assert not offenders, (
        f"{CONSTRUCTED_TYPE} may only be constructed in meridian.application.identity "
        f"(P-5, DEC-0004 rule 6); constructed in: {offenders}"
    )


def test_the_detector_catches_both_call_forms() -> None:
    """Without this, the audit above could pass because the detector is broken
    rather than because nothing constructs an Actor."""
    assert _constructs_actor("a = Actor(kind='human', id='yining')")
    assert _constructs_actor("a = domain.Actor(kind='human', id='yining')")


def test_the_detector_catches_parsing_an_actor_from_a_string() -> None:
    """`Actor.from_str("engine:x")` builds an Actor as surely as the constructor,
    and would forge the engine-only `complete_review` (spec §6)."""
    assert _constructs_actor('a = Actor.from_str("engine:x")')
    assert _constructs_actor('a = binnacle_core.Actor.from_str("engine:x")')


def test_the_detector_ignores_the_name_outside_a_call() -> None:
    """The word appears in prose and in type annotations throughout the
    codebase; only construction is forbidden."""
    assert not _constructs_actor("def f(actor: Actor) -> Actor: return actor")
    assert not _constructs_actor('MESSAGE = "only identity may build an Actor()"')


def test_the_walk_actually_reaches_this_repository_s_sources() -> None:
    """Guards the test above against becoming a no-op by path drift: if
    `_python_sources()` ever returns nothing, the assertion passes for the
    wrong reason."""
    assert _python_sources(), f"no Python sources found under {REPO_ROOT / 'packages'}"
