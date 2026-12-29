"""What the store gives of a project, as the facts of its progress. Pure."""

import logging
from collections.abc import Sequence
from uuid import UUID

from meridian.application.authoring.content import component_names, open_items
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.placement import placement
from meridian.application.projects.facts import DocFact
from meridian.application.projects.ports import StoredDocument, StoredProjects, TddContent
from meridian.domain.authoring import StoredContent

logger = logging.getLogger(__name__)


def by_project(stored: StoredProjects) -> dict[UUID, list[StoredDocument]]:
    """The documents of each root document, the root first, else in the order they were made."""
    parents = {d.id: d.parent_id for d in stored.documents}
    found: dict[UUID, list[StoredDocument]] = {}
    for doc in stored.documents:
        root = doc.id
        while (parent := parents[root]) is not None:
            root = parent
        found.setdefault(root, []).append(doc)
    return found


def doc_fact(doc: StoredDocument, running: bool) -> DocFact:
    return DocFact(
        id=doc.id,
        doc_type=doc.doc_type,
        title=doc.title,
        state="ratified" if doc.state == "ratified" else "draft",
        component=doc.component,
        has_text=_has_text(doc),
        waiting=open_items(doc.declaration_version, doc.open_items),
        running=running,
        parent_id=doc.parent_id,
    )


def _has_text(doc: StoredDocument) -> bool:
    """Whether an agent or a person wrote in it: not only the link to the parent and the research,
    which Meridian writes. A draft or a suggestion that waits for the owner counts."""
    if doc.state == "ratified" or doc.suggested:
        return True
    if not doc.filled:
        return False
    sections = load_declaration(doc.declaration_version).document_type(doc.doc_type).sections
    return any(s.populated_by == "agent" and s.id in doc.filled for s in sections)


def components(contents: Sequence[TddContent]) -> tuple[tuple[str, str], ...]:
    latest = next((c for c in contents if c.latest), None)
    if latest is None:
        return ()
    load_declaration(latest.declaration_version)  # an unknown one: the content cannot be read
    return tuple(component_names(StoredContent.model_validate(latest.content).structured).items())


def ratified_system(contents: Sequence[TddContent]) -> str | None:
    """The system that the last ratified revision of a TDD names."""
    for content in contents:
        if content.ratified:
            try:
                declaration = load_declaration(content.declaration_version)
                stored = StoredContent.model_validate(content.content)
                return placement(declaration, stored.as_document_content()).system
            except Exception:  # the chosen system then stands, as in `ProjectSystems`
                logger.warning("the ratified TDD %s was not read", content.tdd_id, exc_info=True)
    return None
