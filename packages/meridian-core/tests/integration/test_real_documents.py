"""The owner's judged documents as cases of an improvement (MERIDIAN-264)."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from psycopg.types.json import Jsonb
from test_frd import latest
from test_improvement_replay import TEXTS, Engine, replay
from test_low_level_start import C1, ratified_tdd
from test_review_runner import review
from test_revise_runner import turn
from test_store_appraisals import row
from test_store_ratify import query, revision_one
from test_tdd_ratify import add, chain, ratify

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.improvement.cases import ReviewCase, chosen_cases, control_cases
from meridian.application.improvement.real_documents import RealDocuments

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


@dataclass
class World:
    """The owner's documents. Each judgement is one second after the one before it."""

    service: AuthoringService
    store: MeridianStore
    judgements: int = 0

    async def judged(self, doc_id: UUID, scope: str = "full") -> UUID:
        """A review of the latest revision, with its result; it gives that revision."""
        base = await self.store.latest_revision(doc_id)
        assert base is not None
        run = await self.service.start_run(doc_id, "review", base.id)
        await self.service.succeed_run(run.id, doc_id, 1, {"review_scope": scope})
        self.judgements += 1
        at = T0 + timedelta(seconds=self.judgements)
        await self.store.add_appraisals([row(doc_id, "round", run_id=run.id, created_at=at)])
        return base.id

    async def cases(self) -> tuple[ReviewCase, ...]:
        return await RealDocuments(ImprovementTable(self.store), self.service).cases()

    async def names(self) -> list[str]:
        return [case.name for case in await self.cases()]

    async def change(self, revision_id: UUID, **structured: Any) -> None:
        """What an old declaration allowed: the sections of a saved revision."""
        await query(
            self.store,
            "UPDATE {s}.revision SET content = jsonb_set(content, '{{structured}}',"
            " content->'structured' || %s) WHERE id = %s",
            Jsonb(structured), revision_id,
        )  # fmt: skip


@pytest.fixture
def world(meridian_store: MeridianStore) -> World:
    return World(AuthoringService(meridian_store, load_declaration()), meridian_store)


async def test_the_first_family_is_for_the_check_and_the_second_for_the_learning(world: World):
    for _ in range(3):
        await world.judged(await revision_one(world.service))
    assert [case.use for case in await world.cases()] == ["check", "learn"]


@pytest.mark.parametrize("broken", ["old", "newest"])
async def test_only_the_newest_document_of_a_name_that_validates_is_read(
    world: World, caplog: pytest.LogCaptureFixture, broken: str
):
    """The first and the third family give the same name, `real-prd`."""
    ids = [await revision_one(world.service) for _ in range(3)]
    await add(world.service, world.store, ids[0], "nfrs",
              {"label": "N1", "statement": "Fast.", "target": "1 s"})  # fmt: skip
    reads = [await world.judged(i) for i in ids]
    await world.change(reads[0 if broken == "old" else 2], goals="Acme")  # no list of items
    used = await latest(world.store, ids[2 if broken == "old" else 0])
    caplog.clear()

    cases = await world.cases()

    assert sorted(c.name for c in cases) == ["real-learning-prd", "real-prd"]
    [case] = [c for c in cases if c.name == "real-prd"]
    assert case.documents[0].content == used.model_dump(mode="json")
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [str(ids[2]) in w.getMessage() for w in warnings] == [True] * (broken == "newest")


async def test_a_later_document_of_a_family_has_the_use_of_its_family(world: World):
    first, second = [await chain(world.service, world.store) for _ in range(2)]
    await world.judged(first[0])
    await world.judged(second[1])
    await world.judged(second[2])
    await world.judged(first[2])
    # a later review of a judged document changes nothing
    await world.judged(second[1])
    assert await world.names() == [
        "real-tdd", "real-learning-tdd", "real-learning-frd", "real-prd",
    ]  # fmt: skip


async def test_it_gives_the_revision_and_the_parents_that_the_first_full_review_read(
    world: World,
):
    prd_id, frd_id, tdd_id = await chain(world.service, world.store)
    ids = (prd_id, frd_id, tdd_id)
    old = [(await latest(world.store, i)).model_dump(mode="json") for i in ids]
    await world.judged(frd_id)
    await world.judged(tdd_id)
    await add(world.service, world.store, tdd_id, "risks", {"risk": "R.", "mitigation": "M."})
    await add(world.service, world.store, prd_id, "nfrs",
              {"label": "N3", "statement": "Late.", "target": "Late"})  # fmt: skip
    await ratify(world.service, world.store, prd_id)
    await world.judged(tdd_id)

    case, frd = await world.cases()
    assert [d.content for d in frd.documents] == old[:2]
    assert [d.doc_type for d in case.documents] == ["prd", "frd", "tdd"]
    assert [d.content for d in case.documents] == old
    assert [d.content for d in case.documents] != [
        (await latest(world.store, i)).model_dump(mode="json") for i in ids
    ]
    prd, *below = case.documents
    assert (prd.title, prd.prefix) == ("Acme", "ACME")
    assert (prd.brief_problem, prd.brief_proposal) == ("Orders get lost.", "Track every order.")
    assert [(d.brief_problem, d.brief_proposal) for d in below] == [(None, None)] * 2
    assert case.defects == {}


async def test_a_narrow_review_that_is_judged_first_is_not_replayed(world: World):
    """The reviews from before the appraiser are not judged, so the first judged one can be
    narrow."""
    prd_id = await revision_one(world.service)
    await world.judged(prd_id, "narrow")
    assert await world.cases() == ()
    await add(world.service, world.store, prd_id, "nfrs",
              {"label": "N1", "statement": "Fast.", "target": "1 s"})  # fmt: skip
    await world.judged(prd_id)
    [case] = await world.cases()
    assert case.documents[0].content == (await latest(world.store, prd_id)).model_dump(mode="json")


async def test_a_low_level_tdd_and_a_document_with_no_judged_review_are_no_case(world: World):
    _, tdd_id = await ratified_tdd(world.service, world.store)
    assert await world.cases() == ()
    low = await world.service.start_child(tdd_id, operator(), C1)
    await world.judged(low.id)
    assert await world.cases() == ()
    assert chosen_cases(control_cases(), await world.cases()) == control_cases()
    # it takes no place in the order of the families: the first real case is for the check
    await world.judged(await revision_one(world.service))
    assert await world.names() == ["real-prd"]


@pytest.mark.parametrize("which", ["reviewed", "parent"])
async def test_a_document_that_does_not_validate_is_left_out_with_a_warning_without_its_title(
    world: World, caplog: pytest.LogCaptureFixture, which: str
):
    prd_id, frd_id, _ = await chain(world.service, world.store)
    await world.judged(frd_id)
    [before] = await world.cases()
    prd, frd = [await world.store.latest_revision(i) for i in (prd_id, frd_id)]
    assert prd is not None and frd is not None
    if which == "reviewed":
        await world.change(frd.id, features="Acme")  # no list of items
    else:
        await world.change(prd.id, goals=[])  # the copy of the PRD cannot be ratified
    caplog.clear()
    cases = await world.cases()
    assert cases == ()
    assert chosen_cases(control_cases(), cases) == control_cases()
    [warning] = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert str(frd_id) in warning.getMessage()
    assert "Acme" not in caplog.text
    # the family keeps its place
    await world.judged(await revision_one(world.service))
    assert await world.names() == ["real-learning-prd"]
    assert before.name == "real-frd"


async def test_a_real_case_can_be_replayed(world: World):
    _, frd_id, _ = await chain(world.service, world.store)
    await world.judged(frd_id)
    [case] = await world.cases()
    async with replay(Engine([turn(review())])).run(case, TEXTS) as done:
        assert (done.run.state, done.refused) == ("succeeded", False)


async def test_the_names_have_no_title(world: World):
    for _ in range(2):
        await world.judged(await revision_one(world.service))
    assert await world.names() == ["real-learning-prd", "real-prd"]
