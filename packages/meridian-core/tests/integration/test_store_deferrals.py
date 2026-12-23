"""The deferrals of decisions (migration 0053): stored with the finding that they settle, read by
repository, and not read once the PR is closed or a person closed them."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.decisions.ports import DeferralStore, NewDeferral
from meridian.application.development.ports import NewEvent, NewFinding


@pytest.fixture
async def tdd_id(meridian_store: MeridianStore) -> UUID:
    return await make_tdd(meridian_store)


def deferral(
    run_id: UUID, tdd_id: UUID, repo_id: UUID, decision_id: UUID, **over: object
) -> NewDeferral:
    base = NewDeferral(
        decision_id=decision_id, repo_id=repo_id, module_id=None, path="store.py", line=88,
        quote="await store.call()", difference="no retry", reason="a one-off import",
        run_id=run_id, tdd_id=tdd_id, work_order="WO-1", deferred_by="human:op",
    )  # fmt: skip
    return replace(base, **over)


async def open_finding(store: MeridianStore, tdd_id: UUID, work_order: str = "WO-1"):  # type: ignore[no-untyped-def]
    repo = await store.add_repo(
        f"git@github.com:acme/{work_order.lower()}.git", "main", None, work_order.lower()
    )
    [run] = await store.start_development(
        tdd_id, 1, [replace(new_run(work_order), repo_id=repo.id)]
    )
    [finding] = await store.add_findings(
        run.id, [NewFinding("decision", "important", "no retry")],
        round=0, sha="h1", actor="meridian", stage="pr",
    )  # fmt: skip
    return repo.id, run, finding


DEFER = NewEvent("human:op", "defer", "h1", {"reason": "a one-off import"})


async def test_defer_settles_the_finding_and_stores_the_deferral(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    store: DeferralStore = meridian_store
    decision = uuid4()
    repo, run, finding = await open_finding(meridian_store, tdd_id)
    await meridian_store.defer_finding(finding.id, deferral(run.id, tdd_id, repo, decision), DEFER)
    [found] = await meridian_store.findings(run.id)
    assert found.state == "deferred"
    assert (await meridian_store.dev_events(run.id))[-1].kind == "defer"
    [row] = await store.open_deferrals(repo)
    assert (row.decision_id, row.finding_id, row.run_id, row.path, row.line) == (
        decision, finding.id, run.id, "store.py", 88
    )  # fmt: skip
    assert (row.title, row.tdd_id, row.work_order, row.closed_at) == ("T", tdd_id, "WO-1", None)
    assert await store.open_deferrals(uuid4()) == []


async def test_defer_is_one_transaction(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    repo, run, finding = await open_finding(meridian_store, tdd_id)
    with pytest.raises(ForeignKeyViolation):  # the module is not there
        await meridian_store.defer_finding(
            finding.id, deferral(run.id, tdd_id, repo, uuid4(), module_id=uuid4()), DEFER
        )
    [found] = await meridian_store.findings(run.id)
    assert found.state == "open"
    assert "defer" not in [e.kind for e in await meridian_store.dev_events(run.id)]


async def test_a_deferral_of_a_closed_pr_is_not_read(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    decision = uuid4()
    repo, run, finding = await open_finding(meridian_store, tdd_id)
    await meridian_store.defer_finding(finding.id, deferral(run.id, tdd_id, repo, decision), DEFER)
    assert len(await meridian_store.deferrals_of([decision])) == 1
    assert await meridian_store.change_run(run.id, "waiting", "closed", None)
    assert await meridian_store.open_deferrals(repo) == []
    assert await meridian_store.deferrals_of([decision]) == []


async def test_a_closed_deferral_is_not_read(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    decision = uuid4()
    repo, run, finding = await open_finding(meridian_store, tdd_id)
    await meridian_store.defer_finding(finding.id, deferral(run.id, tdd_id, repo, decision), DEFER)
    [row] = await meridian_store.open_deferrals(repo)
    await meridian_store.close_deferral(row.id)
    assert await meridian_store.open_deferrals(repo) == []
    assert await meridian_store.deferrals_of([decision]) == []
    with pytest.raises(LookupError):
        await meridian_store.close_deferral(uuid4())


async def test_deferrals_of_a_decision_come_newest_first(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    decision, other = uuid4(), uuid4()
    for n, d in enumerate([decision, other, decision]):
        repo, run, finding = await open_finding(meridian_store, tdd_id, f"WO-{n}")
        await meridian_store.defer_finding(
            finding.id, deferral(run.id, tdd_id, repo, d, work_order=f"WO-{n}"), DEFER
        )
    rows = await meridian_store.deferrals_of([decision])
    assert [r.work_order for r in rows] == ["WO-2", "WO-0"]
    assert await meridian_store.deferrals_of([]) == []
