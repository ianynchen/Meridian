"""Where the design of a TDD is built (docs/superpowers/specs/2026-12-07-tickets-design.md,
Part 1, "Checks"): the system that it changes, and the module and the repo of each component.

The sections are found by their shape: the section whose item has the field `system`, and the
section whose item has the fields `repo` and `repo_op`. When that item also has `module` and
`module_op` (v29) the form is the new one: the TDD names a module for each component and the
repo only of a new module. A declaration without them (v26 and before) gets none of these checks.

- `system-missing`, `module-missing` and `repo-missing` (`check_placement`, completeness codes:
  the gate reads them, a save is not refused);
- the other codes (`check_systems`, the Ratify gate only): against the names in Systems
  (`Registered`). The old form (v27, v28) has `system-unknown`, `repo-unknown` and `repo-exists`;
  a repo with no `repo_op` exists.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from meridian.application.docmodel.work_orders import with_ids
from meridian.application.ports import Registered
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType, Section

_SYSTEM, _SYSTEM_OP, _MODULE, _MODULE_OP = "system", "system_op", "module", "module_op"
_REPO, _REPO_OP, _NAME, _NEW = "repo", "repo_op", "name", "new"


class Step(str):
    """A reason why something cannot start that is also what the owner does about it, for example
    "Confirm the check command of api"."""

    __slots__ = ()


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    module: str | None
    module_op: str | None
    repo: str | None
    repo_op: str | None
    why: str | None = None  # why it has no repo now; Systems sets it


@dataclass(frozen=True)
class Placement:
    """The system that a TDD names, and its components. `modules_form`: the type has `module`
    (v29); False: the old form, a repo for each component."""

    system: str | None
    system_op: str | None
    components: list[Component]
    modules_form: bool

    def repo_of(self, component: str) -> tuple[str, str | None, str | None]:
        """The name, the repo and the repo_op of `component`; its id and no repo when the TDD
        does not have it."""
        return next(
            ((c.name, c.repo, c.repo_op) for c in self.components if c.id == component),
            (component, None, None),
        )

    def why_of(self, component: str) -> str | None:
        """Why `component` has no repo now (None: no reason is recorded)."""
        return next((c.why for c in self.components if c.id == component), None)


@dataclass(frozen=True)
class Ratified:
    """A ratified placement: the document, its latest ratification, and the placement of the
    revision that it covers."""

    document_id: UUID
    ratification_id: UUID
    place: Placement


def _section(doc_type: DocumentType, *fields: str) -> Section | None:
    for section in doc_type.sections:
        if section.item and set(fields) <= {f.name for f in section.item.fields}:
            return section
    return None


def _text(item: Mapping[str, object], name: str) -> str | None:
    value = item.get(name)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _found(
    declaration: Declaration, content: DocumentContent
) -> tuple[Section | None, Section | None, Placement]:
    doc_type = declaration.document_type(content.document_type)
    where, parts = _section(doc_type, _SYSTEM), _section(doc_type, _REPO, _REPO_OP)
    record: Sequence[object] = content.structured.get(where.id, ()) if where else ()
    first = record[0] if record and isinstance(record[0], Mapping) else {}
    items = with_ids(content.structured.get(parts.id, ())) if parts else {}
    components = [
        Component(
            item_id,
            _text(item, _NAME) or item_id,
            _text(item, _MODULE),
            _text(item, _MODULE_OP),
            _text(item, _REPO),
            _text(item, _REPO_OP),
        )
        for item_id, item in items.items()
    ]
    modules_form = _section(doc_type, _MODULE, _MODULE_OP) is not None
    placed = Placement(_text(first, _SYSTEM), _text(first, _SYSTEM_OP), components, modules_form)
    return where, parts, placed


def has_placement(doc_type: DocumentType) -> bool:
    """Whether the type names the system that it changes (a TDD under v27 and later)."""
    return _section(doc_type, _SYSTEM) is not None


def placement(declaration: Declaration, content: DocumentContent) -> Placement:
    """The system and the components of `content`; empty under a declaration without them."""
    return _found(declaration, content)[2]


def _finding(code: str, section: Section, item: str | None, field: str, message: str) -> DocFinding:
    return DocFinding(code=code, section=section.id, item=item, field=field, message=message)


def check_placement(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """`system-missing`, `module-missing` and `repo-missing`."""
    where, parts, found = _found(declaration, content)
    findings = []
    if where is not None and found.system is None:
        findings.append(
            _finding(
                "system-missing", where, None, _SYSTEM, "Name the system that this design changes"
            )
        )
    if parts is None:
        return findings
    for c in found.components:
        if not found.modules_form:
            if c.repo is None:
                findings.append(
                    _finding("repo-missing", parts, c.id, _REPO, f"Name the repo of {c.name}")
                )
        elif c.module is None:
            findings.append(
                _finding("module-missing", parts, c.id, _MODULE, f"Name the module of {c.name}")
            )
        elif c.module_op == _NEW and c.repo is None:
            findings.append(
                _finding("repo-missing", parts, c.id, _REPO, f"Name the repo of {c.name}")
            )
    return findings


def check_systems(
    declaration: Declaration, content: DocumentContent, registered: Registered
) -> list[DocFinding]:
    """The codes that need the names in Systems; the code of a missing name is left to
    `check_placement`."""
    where, parts, found = _found(declaration, content)
    if where is None or parts is None:
        return []
    if not found.modules_form:
        return _check_old_form(where, parts, found, registered)
    findings = []
    if found.system is not None:
        known = found.system in registered.systems
        if found.system_op != _NEW and not known:
            findings.append(
                _finding("system-unknown", where, None, _SYSTEM,
                         f"No system named {found.system} in Systems: add it in Systems, or"
                         " mark it new")
            )  # fmt: skip
        elif found.system_op == _NEW and known:
            findings.append(
                _finding("system-exists", where, None, _SYSTEM_OP,
                         f"{found.system} exists in Systems: mark it existing")
            )  # fmt: skip
    first_of: dict[str, Component] = {}  # a new module: the first component that names it
    for c in found.components:
        if c.module is None:
            continue  # `module-missing`
        if c.module_op != _NEW:
            if c.module not in registered.modules:
                findings.append(
                    _finding("module-unknown", parts, c.id, _MODULE,
                             f"{c.name}: no module named {c.module} in Systems: confirm it in"
                             " Systems, or mark it new")
                )  # fmt: skip
            continue  # the repo of an existing module is not read
        if c.module in registered.modules:
            findings.append(
                _finding("module-exists", parts, c.id, _MODULE_OP,
                         f"{c.name}: a module named {c.module} exists in Systems: mark it"
                         " existing")
            )  # fmt: skip
        if c.repo is None:
            continue  # `repo-missing`
        findings += _check_repo(
            parts, c, registered, f"a repo named {c.repo} exists in Systems: mark it existing"
        )
        other = first_of.setdefault(c.module, c)
        if other.repo is not None and other.repo != c.repo:
            findings.append(
                _finding("module-repo-differs", parts, c.id, _REPO,
                         f"{c.name}: the new module {c.module} has the repo {other.repo} in"
                         f" {other.name}: use one repo")
            )  # fmt: skip
    return findings


def _check_repo(
    parts: Section, c: Component, registered: Registered, exists: str
) -> list[DocFinding]:
    """`repo-unknown` or `repo-exists` for the repo of `c`; `exists` is the rest of the `repo-exists` message."""
    assert c.repo is not None
    if c.repo_op != _NEW and c.repo not in registered.repos:
        message = f"{c.name}: no repo named {c.repo} in Systems: add it in Systems or mark it new"
        return [_finding("repo-unknown", parts, c.id, _REPO, message)]
    if c.repo_op == _NEW and c.repo in registered.repos:
        message = f"{c.name}: {exists}"
        return [_finding("repo-exists", parts, c.id, _REPO_OP, message)]
    return []


def _check_old_form(
    where: Section, parts: Section, found: Placement, registered: Registered
) -> list[DocFinding]:
    """`system-unknown`, `repo-unknown` and `repo-exists` of v27 and v28."""
    if found.system is None:
        return []
    if found.system not in registered.systems:
        return [
            _finding("system-unknown", where, None, _SYSTEM,
                     f"No system named {found.system} in Systems")
        ]  # fmt: skip
    findings = []
    for c in found.components:
        if c.repo is not None:  # else `repo-missing`
            exists = f"{c.repo} exists in {found.system}; mark it existing"
            findings += _check_repo(parts, c, registered, exists)
    return findings


def describe_placement_checks(doc_type: DocumentType) -> list[str]:
    """One line for each check of this module that runs on this type."""
    where, parts = _section(doc_type, _SYSTEM), _section(doc_type, _REPO, _REPO_OP)
    if parts is not None and _section(doc_type, _MODULE, _MODULE_OP) is not None:
        assert where is not None
        return [
            (
                f"{where.id}: Ratify needs a {_SYSTEM}: the name of a system in Systems, or a new one"
                f" ({_SYSTEM_OP} {_NEW})"
            ),
            (
                f"{parts.id}: Ratify needs a {_MODULE} for each item: the name of a module in"
                f" Systems, or a new one ({_MODULE_OP} {_NEW})"
            ),
            (
                f"{parts.id}: Ratify needs a {_REPO} for each new module: a repo in Systems, or a new"
                f" one ({_REPO_OP} {_NEW})"
            ),
        ]
    lines = (
        [f"{where.id}: Ratify needs a {_SYSTEM}: the name of a system in Systems"] if where else []
    )
    if parts is not None:
        lines.append(
            f"{parts.id}: Ratify needs a {_REPO} for each item: a repo of the {_SYSTEM}, or a"
            f" new one ({_REPO_OP} {_NEW}) that the {_SYSTEM} does not have"
        )
    return lines
