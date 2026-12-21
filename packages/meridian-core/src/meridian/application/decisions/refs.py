"""What the references of a Binnacle decision name: its document and its subjects."""

from uuid import UUID

from binnacle_core import Decision, Ref

from meridian.application.decisions.model import ScopeEntry
from meridian.application.sweep import DOCUMENT_KIND, MODULE_KIND, SYSTEM_KIND


def document_of(d: Decision) -> UUID | None:
    return next((UUID(r.identifier) for r in d.refs if r.kind == DOCUMENT_KIND), None)


def is_subject(r: Ref) -> bool:
    return r.role == "subject" and r.kind in (SYSTEM_KIND, MODULE_KIND)


def applies_of(d: Decision, entries: dict[UUID, ScopeEntry]) -> tuple[ScopeEntry, ...]:
    """The entries of its system and module subjects; an id with no entry is left out."""
    return tuple(
        e for r in d.refs if is_subject(r) if (e := entries.get(UUID(r.identifier))) is not None
    )
