"""What the references of a Binnacle decision name: its document and its subjects."""

from uuid import UUID

from binnacle_core import Decision

from meridian.application.decisions.catalog import EVERYTHING
from meridian.application.decisions.model import ScopeEntry
from meridian.application.subjects import Work, is_everything, is_subject, readers_of
from meridian.application.sweep import DOCUMENT_KIND


def document_of(d: Decision) -> UUID | None:
    return next((UUID(r.identifier) for r in d.refs if r.kind == DOCUMENT_KIND), None)


def applies_of(d: Decision, entries: dict[UUID, ScopeEntry]) -> tuple[ScopeEntry, ...]:
    """Everything, if it names it, then the entries of its system and module subjects; an id with
    no entry is left out."""
    return (
        *((EVERYTHING,) if any(map(is_everything, d.refs)) else ()),
        *(e for r in d.refs if is_subject(r) if (e := entries.get(UUID(r.identifier))) is not None),
    )


def readers_view(d: Decision) -> tuple[Work, ...]:
    """Its readers, `design` then `code`. The one place of this order."""
    return tuple(w for w in ("design", "code") if w in readers_of(d))
