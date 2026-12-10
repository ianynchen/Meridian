"""Where the design of a TDD is built (docs/superpowers/specs/2026-12-07-tickets-design.md,
Part 1, "Checks"): the system that it changes and the repo of each component.

The sections are found by their shape: the section whose item has the field `system`, and the
section whose item has the fields `repo` and `repo_op`. A declaration without them (v26 and
before) gets none of these checks.

- `system-missing` and `repo-missing` (`check_placement`, completeness codes: the gate reads
  them, a save is not refused): no system, a component with no repo;
- `system-unknown`, `repo-unknown`, `repo-exists` (`check_systems`, the Ratify gate only):
  against the repo names of the system in the Systems list. A repo with no `repo_op` exists.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from meridian.application.docmodel.work_orders import with_ids
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType, Section

_SYSTEM, _REPO, _REPO_OP, _NAME, _NEW = "system", "repo", "repo_op", "name", "new"


@dataclass(frozen=True)
class Placement:
    """The system that a TDD names, and each component: (item id, name, repo, repo_op)."""

    system: str | None
    components: list[tuple[str, str, str | None, str | None]]

    def repo_of(self, component: str) -> tuple[str, str | None, str | None]:
        """The name, the repo and the repo_op of `component`; its id and no repo when the TDD
        does not have it."""
        return next(
            ((n, r, op) for item_id, n, r, op in self.components if item_id == component),
            (component, None, None),
        )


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
        (item_id, _text(item, _NAME) or item_id, _text(item, _REPO), _text(item, _REPO_OP))
        for item_id, item in items.items()
    ]
    return where, parts, Placement(_text(first, _SYSTEM), components)


def has_placement(doc_type: DocumentType) -> bool:
    """Whether the type names the system that it changes (a TDD under v27 and later)."""
    return _section(doc_type, _SYSTEM) is not None


def placement(declaration: Declaration, content: DocumentContent) -> Placement:
    """The system and the components of `content`; empty under a declaration without them."""
    return _found(declaration, content)[2]


def check_placement(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """`system-missing` and `repo-missing`."""
    where, parts, found = _found(declaration, content)
    findings = []
    if where is not None and found.system is None:
        findings.append(
            DocFinding(
                code="system-missing", section=where.id, item=None, field=_SYSTEM,
                message="Name the system that this design changes",
            )
        )  # fmt: skip
    if parts is not None:
        findings += [
            DocFinding(
                code="repo-missing", section=parts.id, item=item_id, field=_REPO,
                message=f"Name the repo of {name}",
            )
            for item_id, name, repo, _ in found.components
            if repo is None
        ]  # fmt: skip
    return findings


def check_systems(
    declaration: Declaration, content: DocumentContent, repos: list[str] | None
) -> list[DocFinding]:
    """`system-unknown`, `repo-unknown` and `repo-exists`, given the repo names of the system
    that `content` names (None: no system has that name). [] when it names no system."""
    where, parts, found = _found(declaration, content)
    if where is None or found.system is None:
        return []
    if repos is None:
        return [
            DocFinding(
                code="system-unknown", section=where.id, item=None, field=_SYSTEM,
                message=f"No system named {found.system} in Systems",
            )
        ]  # fmt: skip
    assert parts is not None  # v27 has both fields
    findings = []
    for item_id, name, repo, repo_op in found.components:
        if repo is None:
            continue  # `repo-missing`
        if repo_op != _NEW and repo not in repos:
            findings.append(
                DocFinding(
                    code="repo-unknown", section=parts.id, item=item_id, field=_REPO,
                    message=f"{name}: no repo named {repo} in {found.system}; add it to the"
                    " system or mark it new",
                )
            )  # fmt: skip
        elif repo_op == _NEW and repo in repos:
            findings.append(
                DocFinding(
                    code="repo-exists", section=parts.id, item=item_id, field=_REPO_OP,
                    message=f"{name}: {repo} exists in {found.system}; mark it existing",
                )
            )  # fmt: skip
    return findings


def describe_placement_checks(doc_type: DocumentType) -> list[str]:
    """One line for each check of this module that runs on this type."""
    where, parts = _section(doc_type, _SYSTEM), _section(doc_type, _REPO, _REPO_OP)
    lines = (
        [f"{where.id}: Ratify needs a {_SYSTEM}: the name of a system in Systems"] if where else []
    )
    if parts is not None:
        lines.append(
            f"{parts.id}: Ratify needs a {_REPO} for each item: a repo of the {_SYSTEM}, or a"
            f" new one ({_REPO_OP} {_NEW}) that the {_SYSTEM} does not have"
        )
    return lines
