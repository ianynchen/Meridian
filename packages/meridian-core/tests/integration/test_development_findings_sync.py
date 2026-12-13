"""`sync_findings`: the one rule for the findings of code, for the loop and the PR poll."""

from uuid import UUID

import pytest
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.development.findings import sync_findings
from meridian.application.development.ports import FindingRow, NewFinding

CI = NewFinding("ci", "important", "The job test failed", quote="boom")


def is_ci(source: str) -> bool:
    return source == "ci"


@pytest.fixture
async def run_id(meridian_store: MeridianStore) -> UUID:
    tdd = await make_tdd(meridian_store)
    [run] = await meridian_store.start_development(tdd, 1, [new_run("WO-1")])
    return run.id


async def rows(store: MeridianStore, run_id: UUID) -> list[FindingRow]:
    return await store.findings(run_id)


async def test_sync_adds_new_and_keeps_known(meridian_store: MeridianStore, run_id: UUID) -> None:
    for _ in range(2):
        await sync_findings(meridian_store, run_id, [CI], is_ci, head="h1", round=0, stage="pre_pr")
    assert [(r.source, r.state) for r in await rows(meridian_store, run_id)] == [("ci", "open")]


async def test_sync_fixes_what_is_gone(meridian_store: MeridianStore, run_id: UUID) -> None:
    await sync_findings(meridian_store, run_id, [CI], is_ci, head="h1", round=0, stage="pr")
    new, read = await sync_findings(
        meridian_store, run_id, [], is_ci, head="h2", round=1, stage="pr"
    )
    [row] = await rows(meridian_store, run_id)
    assert new == [] and read == {row.id}
    assert (row.state, row.closed_sha) == ("fixed", "h2")


async def test_sync_keeps_two_equal_lines(meridian_store: MeridianStore, run_id: UUID) -> None:
    await sync_findings(meridian_store, run_id, [CI, CI], is_ci, head="h1", round=0, stage="pr")
    assert len(await rows(meridian_store, run_id)) == 2
    await sync_findings(meridian_store, run_id, [CI, CI], is_ci, head="h2", round=1, stage="pr")
    assert len(await rows(meridian_store, run_id)) == 2


async def test_sync_writes_the_stage(meridian_store: MeridianStore, run_id: UUID) -> None:
    await sync_findings(meridian_store, run_id, [CI], is_ci, head="h1", round=0, stage="pr")
    assert [r.stage for r in await rows(meridian_store, run_id)] == ["pr"]


async def test_sync_leaves_other_sources(meridian_store: MeridianStore, run_id: UUID) -> None:
    weak = NewFinding("weakened-check", "important", "a skip")
    await meridian_store.add_findings(run_id, [weak], round=0, sha="h1", actor="meridian")
    _, read = await sync_findings(meridian_store, run_id, [], is_ci, head="h2", round=1, stage="pr")
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.closed_sha) == ("open", None) and read == set()
