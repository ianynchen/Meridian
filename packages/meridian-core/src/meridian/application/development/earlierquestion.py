"""The question to the owner about the changed test of an earlier scenario (MERIDIAN-294): where it
goes, what the stop of the run keeps of it, and what a later start reads from there."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any
from uuid import UUID

from meridian.application.development.coding import owner_answer
from meridian.application.development.earlierlinks import Link
from meridian.application.development.earlierrules import EarlierQuestion
from meridian.application.development.ports import DevelopmentDocuments, DevEventRow, DevRunRow
from meridian.application.development.raiseitem import raise_question
from meridian.application.docmodel.integration import system_scenarios_id
from meridian.application.docmodel.work_orders import refs, with_ids
from meridian.application.ports import ThreadRow
from meridian.domain.docmodel import Declaration

type _Asked = tuple[str, str, str]  # the document, the scenario and the sha of its text


async def raise_earlier(
    documents: DevelopmentDocuments, declaration: Declaration, run: DevRunRow,
    asked: EarlierQuestion,
) -> ThreadRow:  # fmt: skip
    """The question on the scenario in its document; for a system scenario on its flow in the TDD,
    as a dispute about a system test."""
    document = await documents.document(asked.document_id)
    target, named = document.id, list(asked.scenarios)
    section = system_scenarios_id(declaration.document_type(document.doc_type))
    if section is not None:
        assert document.parent_id is not None  # an integration plan has its TDD
        ratified = await documents.latest_ratification(document.id)
        assert ratified is not None  # the text of the scenario came from it
        content = await documents.stored_revision(ratified.revision_id)
        held = with_ids(content.structured.get(section, ()))
        target = document.parent_id
        named = [f for s in asked.scenarios if s in held for f in refs(held[s], "flows")]
    note = f"{asked.question}\n\nThe work order: {run.work_order} ({run.title})"
    return await raise_question(documents, declaration, target, named, note)


def stop_detail(asked: EarlierQuestion) -> dict[str, object]:
    """`earlier` of the `stopped` event, for `questions` and `ratify_first`; with its `thread_id`,
    one of `asked` of the `earlier_tests` event."""
    return {
        "document_id": str(asked.document_id), "scenarios": list(asked.scenarios),
        "text_shas": list(asked.text_shas),
    }  # fmt: skip


def questions(events: Sequence[DevEventRow]) -> Iterator[tuple[UUID, list[_Asked]]]:
    """The thread of each question of the run, and what it is about: a question that stopped the
    run, then those after the pull request, where the run does not stop. Oldest first."""
    for event in events:
        detail: Any = event.detail
        if event.kind == "stopped" and isinstance(detail.get("earlier"), Mapping):
            found = [detail["earlier"] | {"thread_id": detail["thread_id"]}]
        else:
            found = detail.get("asked", []) if event.kind == "earlier_tests" else []
        for q in found:
            about = zip(q["scenarios"], q["text_shas"], strict=True)
            yield UUID(q["thread_id"]), [(q["document_id"], *of) for of in about]


async def answers_of(
    documents: DevelopmentDocuments, run: DevRunRow, events: Sequence[DevEventRow],
    links: Sequence[Link],
) -> list[tuple[Link, str]]:  # fmt: skip
    """The answers of the owner about the text that each link has now, oldest first."""
    said: dict[_Asked, list[str]] = {}
    for thread_id, about in questions(events):
        answer = await owner_answer(documents, run, thread_id)
        if answer is not None:
            for key in about:
                said.setdefault(key, []).append(answer)
    found = [(k, said.get((str(k.document_id), k.scenario, k.text_sha))) for k in links]
    return [(link, "\n".join(answers)) for link, answers in found if answers]


async def ratify_first(
    documents: DevelopmentDocuments, events: Sequence[DevEventRow]
) -> str | None:
    """Why a run cannot start again after its last stop: the document of its question has a
    correction that is not ratified, so the check would read the old text."""
    last = next((e for e in reversed(events) if e.kind == "stopped"), None)
    earlier = last.detail.get("earlier") if last else None
    if not isinstance(earlier, Mapping):
        return None
    document_id = UUID(str(earlier["document_id"]))
    try:
        view = await documents.document_view(document_id)
        ratified = await documents.latest_ratification(document_id)
    except LookupError:
        return None
    latest = view.latest_revision
    changed = latest is not None and ratified is not None and latest.id != ratified.revision_id
    return f"Ratify {view.document.title} first" if view.live_proposal or changed else None
