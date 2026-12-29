"""The part of a prompt that gives the system of the document's project (MERIDIAN-277)."""

from collections.abc import Awaitable, Callable
from uuid import UUID

from meridian.application.assistants.prompts import project_system_part
from meridian.application.ports import DocumentRow

#: The system name of the project of a document, or None (`ProjectSystems.name_for_document`):
#: `projects` is a higher layer, so the runner gets the function when it is made.
ProjectSystemName = Callable[[UUID], Awaitable[str | None]]


async def project_system(lookup: ProjectSystemName | None, doc: DocumentRow) -> str | None:
    """The part for a run on `doc`, a PRD or a TDD; None: no system, so the prompt has none."""
    name = None if lookup is None else await lookup(doc.id)
    return None if name is None else project_system_part(name, tdd=doc.doc_type == "tdd")
