"""The table `appraisal` (migration 0055) and its store (MERIDIAN-256)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation
from test_store_agent_sessions import session
from test_store_ratify import blocking, recommendation, revision_one

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import AppraisalRow, AppraisalStore, AppraisalView

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def reviewed_round(
    service: AuthoringService, store: MeridianStore
) -> tuple[UUID, UUID, list[UUID]]:
    """A document with two items and one review run."""
    doc_id = await revision_one(service, [blocking(), recommendation()])
    run = await store.start_run(doc_id, "review", None)
    return doc_id, run.id, [t.id for t in await store.open_threads(doc_id)]


def row(document_id: UUID, view: AppraisalView, **over: object) -> AppraisalRow:
    base = AppraisalRow(
        id=uuid4(), document_id=document_id, view=view, run_id=None, thread_id=None,
        session_id="appraiser-1", topic="Order limit", reason="No document says it.", quote="",
        need=None, document=None, form=None, missed=None, threads=(), sure=True, created_at=T0,
    )  # fmt: skip
    return replace(base, **over)


def group(document_id: UUID, run_id: UUID, items: list[UUID]) -> list[AppraisalRow]:
    """One row of each view, as the appraiser writes a round."""
    at = [T0 + timedelta(seconds=n) for n in range(5)]
    return [
        row(document_id, "raised", run_id=run_id, thread_id=items[0], need="decision",
            document="prd", form="good", quote="Orders get lost.", created_at=at[0]),
        row(document_id, "missed", run_id=run_id, thread_id=items[0], missed="came-later",
            sure=False, created_at=at[1]),
        row(document_id, "round", run_id=run_id, created_at=at[2]),
        row(document_id, "not-asked", run_id=run_id, threads=tuple(items), created_at=at[3]),
        row(document_id, "later-text", run_id=run_id, created_at=at[4]),
    ]  # fmt: skip


async def test_a_row_comes_back_as_it_was_written_for_each_view(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    store: AppraisalStore = meridian_store
    doc_id, run_id, items = await reviewed_round(service, meridian_store)
    rows = group(doc_id, run_id, items)
    await store.add_appraisals(rows)
    assert await store.appraisals([doc_id]) == rows
    assert await store.appraisals([uuid4()]) == []


async def test_a_second_appraisal_of_a_round_adds_nothing(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, run_id, items = await reviewed_round(service, meridian_store)
    first = group(doc_id, run_id, items)
    await meridian_store.add_appraisals(first)
    await meridian_store.add_appraisals(group(doc_id, run_id, items))
    assert await meridian_store.appraisals([doc_id]) == first
    # An item of the second group goes by its own rule: it has no row yet, so it is kept.
    late = row(doc_id, "raised", run_id=run_id, thread_id=items[1], created_at=T0 + timedelta(1))
    await meridian_store.add_appraisals([late, *group(doc_id, run_id, items)])
    assert await meridian_store.appraisals([doc_id]) == [*first, late]


async def test_two_appraisals_of_one_round_at_the_same_time_give_one_result(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, run_id, items = await reviewed_round(service, meridian_store)
    both = [group(doc_id, run_id, items), group(doc_id, run_id, items)[::-1]]
    await asyncio.gather(*(meridian_store.add_appraisals(rows) for rows in both))
    stored = await meridian_store.appraisals([doc_id])
    assert sorted(r.view for r in stored) == [
        "later-text",
        "missed",
        "not-asked",
        "raised",
        "round",
    ]


async def test_a_thread_has_one_result_for_each_view(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, _, items = await reviewed_round(service, meridian_store)
    first = row(doc_id, "raised", thread_id=items[0])
    await meridian_store.add_appraisals([first])
    missed = row(doc_id, "missed", thread_id=items[0], created_at=T0 + timedelta(1))
    await meridian_store.add_appraisals([row(doc_id, "raised", thread_id=items[0]), missed])
    assert await meridian_store.appraisals([doc_id]) == [first, missed]


@pytest.mark.parametrize(
    "bad",
    [
        {"view": "other"},
        {"view": "raised"},
        {"view": "later-text", "document_id": uuid4()},
        {"view": "round", "run_id": None},
        {"view": "round", "thread_id": True},
    ],
)
async def test_a_bad_row_leaves_none_of_its_group(
    service: AuthoringService, meridian_store: MeridianStore, bad: dict[str, object]
) -> None:
    doc_id, run_id, items = await reviewed_round(service, meridian_store)
    if bad.get("thread_id"):
        bad = {**bad, "thread_id": items[0]}
    good = row(doc_id, "round", run_id=run_id)  # the store writes the round row first
    with pytest.raises((CheckViolation, ForeignKeyViolation)):
        await meridian_store.add_appraisals([good, replace(good, id=uuid4(), **bad)])
    assert await meridian_store.appraisals([doc_id]) == []


async def test_a_correction_keeps_the_answers_of_the_agent(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, _, items = await reviewed_round(service, meridian_store)
    written = row(doc_id, "raised", thread_id=items[0], need="decision", form="good")
    await meridian_store.add_appraisals([written])
    corrected = {"need": "nothing", "document": "prd", "form": "no-options"}
    got = await meridian_store.correct_appraisal(written.id, corrected, operator().as_str())
    assert got.corrected_at is not None
    assert got == replace(
        written, corrected=corrected, corrected_by=operator().as_str(),
        corrected_at=got.corrected_at,
    )  # fmt: skip
    assert await meridian_store.appraisals([doc_id]) == [got]
    with pytest.raises(LookupError):
        await meridian_store.correct_appraisal(uuid4(), corrected, operator().as_str())


async def test_ratified_documents_gives_only_the_ratified_ones(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ratified = await revision_one(service)
    await service.create_document(
        doc_type="prd", title="Draft", prefix="DRF", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    assert await meridian_store.ratified_documents() == []
    await service.ratify(ratified, revision_seq=1, actor=operator())
    assert await meridian_store.ratified_documents() == [ratified]


async def test_sessions_by_id_gives_the_latest_row_of_each_id(
    meridian_store: MeridianStore,
) -> None:
    first = session(session_id="s-1")
    later = session(session_id="s-1", turns=2, started_at=first.started_at + timedelta(1))
    other = session(session_id="s-2")
    for added in (later, first, other):
        await meridian_store.add_agent_session(added)
    got = await meridian_store.sessions_by_id(["s-1", "s-2", "s-none"])
    assert got == {"s-1": later, "s-2": other}
    assert await meridian_store.sessions_by_id([]) == {}
