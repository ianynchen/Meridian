"""The development run tables (migration 0039) and their store methods."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, UndefinedColumn, UndefinedTable
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService
from meridian.application.development.ports import (
    IntegrationRecord,
    NewEvent,
    NewFinding,
    NewRun,
    Severity,
    StepResult,
)
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

STARTED = NewEvent(actor="meridian", kind="started", sha="abc")


async def make_tdd(store: MeridianStore, title: str = "Acme") -> UUID:
    service = AuthoringService(store, load_declaration())
    doc = await service.create_document(
        doc_type="prd", title=title, prefix="ACME", brief_problem="p",
        brief_proposal="q", actor=operator(),
    )  # fmt: skip
    return doc.id


@pytest.fixture
async def tdd_id(meridian_store: MeridianStore) -> UUID:
    return await make_tdd(meridian_store)


def new_run(work_order: str, plan_id: UUID | None = None) -> NewRun:
    return NewRun(
        plan_id=plan_id or uuid4(), plan_revision_id=uuid4(), component="orders",
        work_order=work_order, title="T", repo_id=uuid4(), branch=f"meridian/{work_order.lower()}",
        base_ref="main", tier="standard",
    )  # fmt: skip


async def test_start_makes_a_queue_and_waiting_runs(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    assert await meridian_store.dev_queue(tdd_id) is None
    runs = [new_run("WO-1"), new_run("WO-2")]
    made = await meridian_store.start_development(tdd_id, 1, runs)
    assert [r.work_order for r in made] == ["WO-1", "WO-2"]
    assert all(r.state == "waiting" and r.tdd_id == tdd_id for r in made)
    first = made[0]
    assert (first.tier_start, first.tier_now) == ("standard", "standard")
    assert (first.plan_id, first.branch, first.base_ref) == (
        runs[0].plan_id,
        "meridian/wo-1",
        "main",
    )
    assert first.base_sha is None and first.report is None and first.started_at is None
    queue = await meridian_store.dev_queue(tdd_id)
    assert queue is not None and (queue.started_from_wave, queue.paused) == (1, False)
    assert await meridian_store.dev_runs(tdd_id) == made
    assert await meridian_store.dev_run(first.id) == first
    assert await meridian_store.dev_run(uuid4()) is None
    assert [q.tdd_id for q in await meridian_store.started_queues()] == [tdd_id]


async def test_a_second_start_makes_no_second_run(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    one = new_run("WO-1")
    first = await meridian_store.start_development(tdd_id, 1, [one])
    await meridian_store.set_paused(tdd_id, True)
    again = await meridian_store.start_development(tdd_id, 2, [one, new_run("WO-2")])
    assert again[0].id == first[0].id
    assert [r.work_order for r in again] == ["WO-1", "WO-2"]
    assert len(await meridian_store.dev_runs(tdd_id)) == 2
    queue = await meridian_store.dev_queue(tdd_id)
    assert queue is not None and (queue.started_from_wave, queue.paused) == (1, False)


async def test_a_closed_run_lets_the_work_order_start_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    one = new_run("WO-1")
    [first] = await meridian_store.start_development(tdd_id, 1, [one])
    assert await meridian_store.change_run(
        first.id, "waiting", "closed", NewEvent("human:op", "stopped")
    )
    [second] = await meridian_store.start_development(tdd_id, 1, [one])
    assert second.id != first.id and second.state == "waiting"
    assert len(await meridian_store.dev_runs(tdd_id)) == 2


async def test_two_starts_at_the_same_time_make_one_run(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    one = new_run("WO-1")
    results = await asyncio.gather(
        *(meridian_store.start_development(tdd_id, 1, [one]) for _ in range(6))
    )
    assert len({r[0].id for r in results}) == 1
    assert len(await meridian_store.dev_runs(tdd_id)) == 1


async def test_a_start_writes_the_event_of_each_run_that_it_makes(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    event = NewEvent("human:op", "started", detail={"wave": 1})
    one = new_run("WO-1")
    await asyncio.gather(
        *(meridian_store.start_development(tdd_id, 1, [one], event) for _ in range(6))
    )
    [run] = await meridian_store.dev_runs(tdd_id)
    assert [(e.actor, e.kind, dict(e.detail)) for e in await meridian_store.dev_events(run.id)] == [
        ("human:op", "started", {"wave": 1})
    ]
    made = await meridian_store.start_development(tdd_id, 1, [one, new_run("WO-2")], event)
    assert [len(await meridian_store.dev_events(r.id)) for r in made] == [1, 1]


async def test_set_paused(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.set_paused(tdd_id, True)
    queue = await meridian_store.dev_queue(tdd_id)
    assert queue is not None and queue.paused


async def test_take_waiting_takes_the_oldest_and_respects_the_limit(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    other = await make_tdd(meridian_store, "Other")
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1"), new_run("WO-2")])
    await meridian_store.start_development(other, 1, [new_run("WO-3")])
    one = await meridian_store.take_waiting(2)
    two = await meridian_store.take_waiting(2)
    assert one is not None and two is not None
    assert (one.work_order, two.work_order) == ("WO-1", "WO-2")
    assert one.state == "coding" and one.started_at is not None
    assert await meridian_store.dev_events(one.id) == []
    # the limit is over all queues
    assert await meridian_store.take_waiting(2) is None
    third = await meridian_store.take_waiting(3)
    assert third is not None and third.work_order == "WO-3"
    assert await meridian_store.take_waiting(9) is None


async def test_take_waiting_skips_a_paused_queue(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    other = await make_tdd(meridian_store, "Other")
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.start_development(other, 1, [new_run("WO-2")])
    await meridian_store.set_paused(tdd_id, True)
    taken = await meridian_store.take_waiting(5)
    assert taken is not None and taken.work_order == "WO-2"
    assert await meridian_store.take_waiting(5) is None


async def test_take_waiting_keeps_started_at_when_set(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    t = await meridian_store.take_waiting(1)
    assert t is not None and t.started_at is not None
    assert await meridian_store.change_run(
        run.id, "coding", "interrupted", NewEvent("meridian", "interrupted")
    )
    assert await meridian_store.change_run(
        run.id, "interrupted", "waiting", NewEvent("human:op", "again")
    )
    again = await meridian_store.take_waiting(1)
    assert again is not None and again.started_at == t.started_at


async def test_simultaneous_takers_fill_one_free_slot_once(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run(f"WO-{n}") for n in range(8)])
    taken = await asyncio.gather(*(meridian_store.take_waiting(1) for _ in range(8)))
    got = [r for r in taken if r is not None]
    assert len(got) == 1
    coding = [r for r in await meridian_store.dev_runs(tdd_id) if r.state == "coding"]
    assert len(coding) == 1
    # and with two free slots, two takers on different rows
    taken = await asyncio.gather(*(meridian_store.take_waiting(3) for _ in range(8)))
    assert len([r for r in taken if r is not None]) == 2
    assert len({r.id for r in taken if r is not None}) == 2


async def test_change_run_moves_the_state_with_fields_and_event(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.take_waiting(1)
    gap = uuid4()
    ok = await meridian_store.change_run(
        run.id, "coding", "coded",
        NewEvent("agent:m", "commit", sha="h1", detail={"n": 1}),
        head_sha="h1", base_sha="b0", report={"done": ["x"]}, gap_document_id=gap, tier_now="complex",
    )  # fmt: skip
    assert ok
    row = await meridian_store.dev_run(run.id)
    assert row is not None
    assert (row.state, row.head_sha, row.base_sha, row.report) == (
        "coded",
        "h1",
        "b0",
        {"done": ["x"]},
    )
    assert (row.gap_document_id, row.tier_now, row.tier_start) == (gap, "complex", "standard")
    [event] = await meridian_store.dev_events(run.id)
    assert (event.actor, event.kind, event.sha, event.detail) == (
        "agent:m",
        "commit",
        "h1",
        {"n": 1},
    )


async def test_change_run_with_a_wrong_expect_changes_nothing(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert not await meridian_store.change_run(run.id, "coding", "coded", STARTED, head_sha="h")
    row = await meridian_store.dev_run(run.id)
    assert row is not None and row.state == "waiting" and row.head_sha is None
    assert await meridian_store.dev_events(run.id) == []


async def test_change_run_refuses_an_unknown_field(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    for bad in ("tdd_id", "created_at", "id = id, state"):
        with pytest.raises(ValueError, match="no such field"):
            await meridian_store.change_run(run.id, "waiting", "coding", STARTED, **{bad: "x"})
    row = await meridian_store.dev_run(run.id)
    assert row is not None and row.state == "waiting"


async def test_events_are_kept_in_order(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.add_event(run.id, NewEvent("agent:m", "commit", sha="a"))
    await meridian_store.add_event(
        run.id, NewEvent("meridian", "refused", detail={"why": "git push"})
    )
    events = await meridian_store.dev_events(run.id)
    assert [(e.kind, e.sha, e.detail) for e in events] == [
        ("commit", "a", {}),
        ("refused", None, {"why": "git push"}),
    ]


async def test_interrupt_runs_moves_only_the_coding_runs(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run(f"WO-{n}") for n in range(3)])
    a = await meridian_store.take_waiting(5)
    b = await meridian_store.take_waiting(5)
    assert a is not None and b is not None
    assert await meridian_store.interrupt_runs("restart") == 2
    for run in (a, b):
        row = await meridian_store.dev_run(run.id)
        assert row is not None and row.state == "interrupted" and row.stop_reason == "restart"
        [event] = await meridian_store.dev_events(run.id)
        assert (event.kind, event.actor, event.detail) == (
            "interrupted",
            "meridian",
            {"reason": "restart"},
        )
    assert [r.state for r in await meridian_store.dev_runs(tdd_id)].count("waiting") == 1
    assert await meridian_store.interrupt_runs("restart") == 0


async def test_a_deleted_tdd_takes_its_runs(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.add_event(run.id, STARTED)
    async with meridian_store.pool.connection() as conn:
        await conn.execute(meridian_store._q("DELETE FROM {s}.document WHERE id = %s"), (tdd_id,))
    assert await meridian_store.dev_run(run.id) is None
    assert await meridian_store.dev_queue(tdd_id) is None


async def test_a_coded_run_takes_a_slot_before_a_waiting_one(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    waiting, coded = await meridian_store.start_development(
        tdd_id, 1, [new_run("WO-1"), new_run("WO-2")]
    )
    assert await meridian_store.change_run(
        coded.id, "waiting", "coded", NewEvent("meridian", "coded")
    )
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state) == (coded.id, "review")
    again = await meridian_store.take_waiting(2)
    assert again is not None and (again.id, again.state) == (waiting.id, "coding")
    assert await meridian_store.take_waiting(2) is None  # both slots held: review + coding


async def test_each_active_state_holds_a_slot_and_is_interrupted(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    runs = await meridian_store.start_development(tdd_id, 1, [new_run(f"WO-{n}") for n in range(4)])
    for run, state in zip(runs, ("review", "fixing", "gate"), strict=False):
        assert await meridian_store.change_run(
            run.id, "waiting", state, NewEvent("meridian", "review")
        )
        assert await meridian_store.take_waiting(1) is None  # the one slot is held
    assert await meridian_store.interrupt_runs("Meridian stopped") == 3
    pr = runs[0]
    assert await meridian_store.change_run(
        pr.id, "interrupted", "pr_open", NewEvent("meridian", "pr_opened"),
        rounds_pre=2, reviewed_sha="r1", pr_number=7, pr_url="https://x/7",
        pr_review_sha="h1",
    )  # fmt: skip
    row = await meridian_store.dev_run(pr.id)
    assert row is not None
    assert (row.rounds_pre, row.reviewed_sha, row.pr_number, row.pr_url) == (
        2,
        "r1",
        7,
        "https://x/7",
    )
    taken = await meridian_store.take_waiting(1)  # pr_open holds no slot
    assert taken is not None and taken.state == "coding"


async def test_findings_are_stored_with_one_event_each(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    rows = await meridian_store.add_findings(
        run.id,
        [NewFinding("weakened-check", "important", "a skip", path="t.py", line=3,
                    quote="@pytest.mark.skip", detail={"k": 1})],
        round=0, sha="abc", actor="meridian",
    )  # fmt: skip
    assert [(r.state, r.stage, r.round, r.raised_sha) for r in rows] == [
        ("open", "pre_pr", 0, "abc")
    ]
    await meridian_store.set_finding(rows[0].id, "fixed", closed_sha="def")
    [found] = await meridian_store.findings(run.id)
    assert (found.state, found.closed_sha, found.detail, found.quote) == (
        "fixed", "def", {"k": 1}, "@pytest.mark.skip"
    )  # fmt: skip
    assert [e.kind for e in await meridian_store.dev_events(run.id)] == ["finding"]


@pytest.mark.fresh_schema
async def test_migration_0040_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        # 0053 holds foreign keys to the tables that 0040 makes
        last = read_migrations(str(MIGRATIONS_DIR)).filter(
            lambda m: m.id in ("0040-dev-review", "0053-decision-check", "0062-outside-problems")
        )
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    [one, two] = await meridian_store.start_development(
        tdd_id, 1, [new_run("WO-1"), new_run("WO-2")]
    )
    ev = NewEvent("meridian", "review")
    assert await meridian_store.change_run(one.id, "waiting", "review", ev)
    with pytest.raises(Exception, match="review state"):  # refused while a run is in a new state
        await asyncio.to_thread(run, "rollback")
    assert await meridian_store.change_run(one.id, "review", "closed", ev)
    await asyncio.to_thread(run, "rollback")  # also proves the 0039 CHECK name is the real one
    with pytest.raises(CheckViolation):
        await meridian_store.change_run(two.id, "waiting", "review", ev)
    await asyncio.to_thread(run, "apply")
    assert await meridian_store.change_run(two.id, "waiting", "review", ev)


async def test_the_integration_record_round_trips(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert run.integration is None
    for record in (
        IntegrationRecord(("tests/test_shop.py", "compose.yaml"), run.plan_revision_id, "abc"),
        IntegrationRecord(
            ("tests/test_shop.py",), run.plan_revision_id, "abc", corrector_session="s-2"
        ),
        IntegrationRecord(
            (), run.plan_revision_id, "abc", step=StepResult("abc", {"SYS-1": "not_found"})
        ),
        None,
    ):
        assert await meridian_store.change_run(
            run.id, "waiting", "waiting", None, integration=record
        )
        found = await meridian_store.dev_run(run.id)
        assert found is not None and found.integration == record


@pytest.mark.fresh_schema
async def test_migration_0059_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(
            lambda m: m.id == "0059-integration-runs"
        )
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedColumn):
        await meridian_store.dev_runs(tdd_id)
    await asyncio.to_thread(run, "apply")
    [found] = await meridian_store.dev_runs(tdd_id)
    assert found.integration is None


async def test_the_verdict_columns_round_trip(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert await meridian_store.change_run(run.id, "waiting", "pr_open", None)
    reasons = [{"kind": "ci", "text": "CI failed on the head: test"}]
    assert await meridian_store.change_run(
        run.id, "pr_open", "pr_open", NewEvent("meridian", "verdict", "abc", {"verdict": "has_issues"}),
        verdict="has_issues", verdict_sha="abc", verdict_reasons=reasons, verdict_comment_id=99,
    )  # fmt: skip
    got = await meridian_store.dev_run(run.id)
    assert got is not None
    assert (got.verdict, got.verdict_sha, got.verdict_reasons, got.verdict_comment_id) == (
        "has_issues", "abc", reasons, 99
    )  # fmt: skip
    assert (await meridian_store.dev_events(run.id))[-1].kind == "verdict"


async def test_merged_columns(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert await meridian_store.change_run(run.id, "waiting", "pr_open", None)
    at = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert await meridian_store.change_run(
        run.id, "pr_open", "merged", NewEvent("meridian", "merged"),
        merged_by="github:octo", merged_at=at,
    )  # fmt: skip
    got = await meridian_store.dev_run(run.id)
    assert got is not None and (got.merged_by, got.merged_at) == ("github:octo", at)
    assert got.verdict_reasons == [] and got.verdict is None


async def test_add_findings_with_stage_pr(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    f = NewFinding("ci", "important", "The CI job test failed")
    await meridian_store.add_findings(run.id, [f], round=0, sha="abc", actor="meridian", stage="pr")
    await meridian_store.add_findings(run.id, [f], round=0, sha="abc", actor="meridian")
    assert [x.stage for x in await meridian_store.findings(run.id)] == ["pr", "pre_pr"]


@pytest.mark.fresh_schema
async def test_migration_0041_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0041-dev-verdict")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    [one] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedColumn):  # the select list names the dropped columns
        await meridian_store.dev_run(one.id)
    await asyncio.to_thread(run, "apply")
    assert await meridian_store.change_run(one.id, "waiting", "waiting", None, verdict="passes")


async def test_rounds_post_and_tier_pr_round_trip(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert (run.rounds_post, run.tier_pr) == (0, None)
    assert await meridian_store.change_run(
        run.id, "waiting", "waiting", None, rounds_post=2, tier_pr="standard"
    )
    got = await meridian_store.dev_run(run.id)
    assert got is not None and (got.rounds_post, got.tier_pr) == (2, "standard")
    with pytest.raises(CheckViolation):
        await meridian_store.change_run(run.id, "waiting", "waiting", None, tier_pr="huge")


async def test_set_finding_detail_replaces_the_text_and_the_detail(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    [row] = await meridian_store.add_findings(
        run.id, [NewFinding("ci", "important", "red", detail={"a": 1, "b": 2})],
        round=0, sha="abc", actor="meridian", stage="pr",
    )  # fmt: skip
    await meridian_store.set_finding_detail(row.id, "redder", {"log": "tail"})
    [found] = await meridian_store.findings(run.id)
    assert (found.scenario, found.detail) == ("redder", {"log": "tail"})


@pytest.mark.fresh_schema
async def test_migration_0042_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0042-dev-pr-rounds")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    [one] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedColumn):  # the select list names the dropped columns
        await meridian_store.dev_run(one.id)
    await asyncio.to_thread(run, "apply")
    assert await meridian_store.change_run(one.id, "waiting", "waiting", None, rounds_post=1)


def _migrate_0043(store: MeridianStore, action: str) -> None:
    backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
    last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0043-dev-pr-review")
    with backend.lock():
        if action == "rollback":
            backend.rollback_migrations(backend.to_rollback(last))
        else:
            backend.apply_migrations(backend.to_apply(last))


async def test_pr_review_sha_round_trips(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    [run] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert run.pr_review_sha is None
    assert await meridian_store.change_run(run.id, "waiting", "pr_open", None)
    assert await meridian_store.change_run(run.id, "pr_open", "pr_review", None)
    assert await meridian_store.change_run(
        run.id, "pr_review", "pr_open", None, pr_review_sha="abc"
    )
    got = await meridian_store.dev_run(run.id)
    assert got is not None and (got.state, got.pr_review_sha) == ("pr_open", "abc")


@pytest.mark.fresh_schema
async def test_migration_0043_refuses_rollback_while_a_run_is_in_pr_review(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [one] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert await meridian_store.change_run(one.id, "waiting", "pr_review", None)
    with pytest.raises(Exception, match="pr_review"):
        await asyncio.to_thread(_migrate_0043, meridian_store, "rollback")
    assert await meridian_store.change_run(one.id, "pr_review", "closed", None)
    await asyncio.to_thread(_migrate_0043, meridian_store, "rollback")


@pytest.mark.fresh_schema
async def test_migration_0043_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [one] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await asyncio.to_thread(_migrate_0043, meridian_store, "rollback")
    with pytest.raises(UndefinedColumn):  # the select list names the dropped column
        await meridian_store.dev_run(one.id)
    with pytest.raises(CheckViolation):  # the old CHECK is back
        await meridian_store.change_run(one.id, "waiting", "pr_review", None)
    await asyncio.to_thread(_migrate_0043, meridian_store, "apply")
    assert await meridian_store.change_run(one.id, "waiting", "pr_review", None)


async def pr_open(
    store: MeridianStore, tdd_id: UUID, work_order: str = "WO-1", *, repo_id: UUID | None = None,
    verdict: str = "has_issues", verdict_sha: str = "h1", rounds_post: int = 0,
    finding: tuple[Severity, Literal["pre_pr", "pr"]] | None = ("important", "pr"),
    pr_review_sha: str | None = "h1", brief_sha: str | None = "h1",
) -> UUID:  # fmt: skip
    """A run with an open PR at head `h1` (reviewed unless `pr_review_sha` is None, briefed unless
    `brief_sha` is None), and
    (severity, stage) of one open finding."""
    one = new_run(work_order)
    if repo_id is not None:
        one = replace(one, repo_id=repo_id)
    [run] = await store.start_development(tdd_id, 1, [one])
    assert await store.change_run(
        run.id, "waiting", "pr_open", None, pr_number=7, head_sha="h1",
        verdict=verdict, verdict_sha=verdict_sha, rounds_post=rounds_post,
        pr_review_sha=pr_review_sha, brief_sha=brief_sha,
    )  # fmt: skip
    if finding is not None:
        severity, stage = finding
        await store.add_findings(
            run.id, [NewFinding("ci", severity, "red")], round=0, sha="h1", actor="meridian",
            stage=stage,
        )  # fmt: skip
    return run.id


async def no_ci_repo(store: MeridianStore, has_ci: bool | None = False, name: str = "a") -> UUID:
    repo = await store.add_repo(f"git@github.com:acme/{name}.git", "main", None, name)
    if has_ci is not None:
        await store.confirm_check(repo.id, "make check", has_ci)
    return repo.id


async def test_a_due_pr_run_takes_the_slot_before_a_coded_and_a_waiting_run(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    _, coded = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1"), new_run("WO-2")])
    assert await meridian_store.change_run(coded.id, "waiting", "coded", None)
    pr = await pr_open(meridian_store, tdd_id, "WO-3")
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (pr, "fixing", 1)
    assert await meridian_store.take_waiting(1) is None  # the fixing run holds the slot


async def test_a_checking_pr_run_is_not_due(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    await pr_open(meridian_store, tdd_id, verdict="checking")
    assert await meridian_store.take_waiting(1) is None


async def test_a_verdict_of_an_older_head_is_not_due(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id, verdict_sha="h0")
    assert await meridian_store.take_waiting(1) is None


async def test_a_pr_run_at_the_cap_is_not_due(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    await pr_open(meridian_store, tdd_id, rounds_post=5)
    assert await meridian_store.take_waiting(1) is None
    four = await pr_open(meridian_store, tdd_id, "WO-2", rounds_post=4)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.rounds_post) == (four, 5)


async def test_only_findings_of_stage_pr_make_a_run_due(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id, "WO-1", finding=("important", "pre_pr"))
    await pr_open(meridian_store, tdd_id, "WO-2", finding=("nit", "pr"))
    assert await meridian_store.take_waiting(1) is None


async def test_a_no_ci_head_without_a_gate_is_due_without_a_round(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await pr_open(meridian_store, tdd_id, repo_id=repo, finding=None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 0)
    # a gate on the head ends it: not due again
    assert await meridian_store.change_run(
        run, "fixing", "pr_open", NewEvent("meridian", "gate", sha="h1")
    )
    assert await meridian_store.take_waiting(1) is None
    # the gate-only pass needs the poll's verdict on this head
    other = await pr_open(
        meridian_store, tdd_id, "WO-2", repo_id=repo, finding=None, verdict_sha="h0"
    )
    assert await meridian_store.take_waiting(1) is None
    assert await meridian_store.change_run(other, "pr_open", "pr_open", None, verdict_sha="h1")
    assert (await meridian_store.take_waiting(1)) is not None


async def test_a_failed_gate_only_pass_is_tried_once_for_each_head(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await pr_open(meridian_store, tdd_id, repo_id=repo, finding=None)
    assert await meridian_store.take_waiting(1) is not None
    failed = NewEvent("meridian", "failed", "h1", {"round": None, "reason": "no gitleaks"})
    assert await meridian_store.change_run(run, "fixing", "pr_open", failed)
    assert await meridian_store.take_waiting(1) is None
    # a failed round on the head does not hold the gate-only pass back
    other = await pr_open(meridian_store, tdd_id, "WO-2", repo_id=repo, finding=None)
    await meridian_store.add_event(
        other, NewEvent("meridian", "failed", "h1", {"round": 1, "reason": "no answer"})
    )
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and taken.id == other
    # a new head tries again
    assert await meridian_store.change_run(
        run, "pr_open", "pr_open", None, head_sha="h2", verdict_sha="h2"
    )
    assert await meridian_store.change_run(other, "fixing", "pr_open", None)
    assert await meridian_store.change_run(
        other, "pr_open", "pr_open", NewEvent("meridian", "gate", sha="h1")
    )
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and taken.id == run


async def test_a_repo_with_ci_or_no_answer_gets_no_gate_only_pass(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    with_ci = await no_ci_repo(meridian_store, True, "ci")
    unknown = await no_ci_repo(meridian_store, None, "unknown")
    await pr_open(meridian_store, tdd_id, "WO-1", repo_id=with_ci, finding=None)
    await pr_open(meridian_store, tdd_id, "WO-2", repo_id=unknown, finding=None)
    assert await meridian_store.take_waiting(2) is None


async def test_a_no_ci_run_at_the_cap_with_a_due_finding_is_not_due(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    await pr_open(meridian_store, tdd_id, repo_id=repo, rounds_post=5)
    assert await meridian_store.take_waiting(1) is None


async def test_a_no_ci_run_with_a_due_finding_takes_a_round(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await pr_open(meridian_store, tdd_id, repo_id=repo, rounds_post=2)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 3)


async def test_a_paused_queue_gives_no_pr_run_a_slot(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id)
    await meridian_store.set_paused(tdd_id, True)
    assert await meridian_store.take_waiting(1) is None


async def test_a_restart_puts_a_fixing_pr_run_back_to_polling(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    pr = await pr_open(meridian_store, tdd_id)
    assert await meridian_store.take_waiting(2) is not None
    [plain] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-2")])
    assert await meridian_store.change_run(plain.id, "waiting", "fixing", None)
    assert await meridian_store.interrupt_runs("restart") == 2
    got = await meridian_store.dev_run(pr)
    assert got is not None and (got.state, got.stop_reason, got.ended_at) == ("pr_open", None, None)
    assert got.rounds_post == 1  # the round of the take stays counted
    assert [(e.kind, e.detail) for e in await meridian_store.dev_events(pr)][-1] == (
        "interrupted", {"reason": "restart"}
    )  # fmt: skip
    other = await meridian_store.dev_run(plain.id)
    assert other is not None and (other.state, other.stop_reason) == ("interrupted", "restart")


def failed_review(sha: str = "h1") -> NewEvent:
    return NewEvent("meridian", "failed", sha, {"pr_review": True, "reason": "no answer"})


async def test_a_pr_open_run_with_no_pr_review_is_taken_first(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    fix = await pr_open(meridian_store, tdd_id, "WO-1")
    # CI failed on the PR (has_issues, an open Important finding) before the review had a slot
    review = await pr_open(meridian_store, tdd_id, "WO-2", pr_review_sha=None)
    _, coded = await meridian_store.start_development(tdd_id, 1, [new_run("WO-3"), new_run("WO-4")])
    assert await meridian_store.change_run(coded.id, "waiting", "coded", None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (
        review,
        "pr_review",
        0,
    )
    assert await meridian_store.change_run(review, "pr_review", "pr_open", None, pr_review_sha="h1")
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state) == (fix, "fixing")


async def test_a_failed_pr_review_on_the_head_is_not_taken_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, finding=None, pr_review_sha=None)
    assert await meridian_store.take_waiting(1) is not None
    assert await meridian_store.change_run(run, "pr_review", "pr_open", failed_review())
    assert await meridian_store.take_waiting(1) is None


async def test_a_failed_pr_review_on_an_old_head_does_not_block_the_new_head(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, finding=None, pr_review_sha=None)
    await meridian_store.add_event(run, failed_review("h0"))
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state) == (run, "pr_review")


async def test_a_reviewed_run_is_not_taken_for_a_review(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id, finding=None, pr_review_sha="h0")
    assert await meridian_store.take_waiting(1) is None


async def test_a_run_whose_review_failed_on_its_head_goes_to_fixing_for_a_due_round(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, pr_review_sha=None)
    await meridian_store.add_event(run, failed_review())
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 1)


async def test_a_failed_pr_review_does_not_block_the_gate_only_pass(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await pr_open(meridian_store, tdd_id, repo_id=repo, finding=None)
    await meridian_store.add_event(run, failed_review())
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 0)


async def test_the_slot_limit_holds_for_a_pr_review(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id, "WO-1", finding=None, pr_review_sha=None)
    await pr_open(meridian_store, tdd_id, "WO-2", finding=None, pr_review_sha=None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and taken.state == "pr_review"
    assert await meridian_store.take_waiting(1) is None  # the review holds the slot
    assert await meridian_store.take_waiting(2) is not None


async def test_a_restart_puts_a_pr_review_run_back_to_pr_open(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, finding=None, pr_review_sha=None)
    assert await meridian_store.take_waiting(1) is not None
    assert await meridian_store.interrupt_runs("restart") == 1
    got = await meridian_store.dev_run(run)
    assert got is not None and (got.state, got.stop_reason, got.ended_at) == ("pr_open", None, None)
    assert got.pr_review_sha is None
    assert [(e.kind, e.detail) for e in await meridian_store.dev_events(run)][-1] == (
        "interrupted", {"reason": "restart"}
    )  # fmt: skip


def _migrate_0044(store: MeridianStore, action: str) -> None:
    backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
    last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0044-dev-pr-brief")
    with backend.lock():
        if action == "rollback":
            backend.rollback_migrations(backend.to_rollback(last))
        else:
            backend.apply_migrations(backend.to_apply(last))


def failed_brief(sha: str = "h1") -> NewEvent:
    return NewEvent("meridian", "failed", sha, {"brief": True, "reason": "x"})


async def test_a_passing_head_is_due_for_its_brief(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, verdict="passes", finding=None, brief_sha=None)
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "pr_brief", 0)


async def test_a_brief_is_due_at_the_round_cap(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    run = await pr_open(meridian_store, tdd_id, rounds_post=5, brief_sha=None)
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "pr_brief", 5)


async def test_a_due_fix_round_comes_before_the_brief(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, rounds_post=2, brief_sha=None)
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 3)


async def test_a_due_brief_comes_before_a_coded_run(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    _, coded = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1"), new_run("WO-2")])
    assert await meridian_store.change_run(coded.id, "waiting", "coded", None)
    brief = await pr_open(
        meridian_store, tdd_id, "WO-3", verdict="passes", finding=None, brief_sha=None
    )
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state) == (brief, "pr_brief")


async def test_a_newer_fix_round_comes_before_an_older_brief(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id, "WO-1", verdict="passes", finding=None, brief_sha=None)
    fix = await pr_open(meridian_store, tdd_id, "WO-2")
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state) == (fix, "fixing")


async def test_no_brief_while_checking_or_on_an_old_verdict(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await pr_open(meridian_store, tdd_id, "WO-1", verdict="checking", finding=None, brief_sha=None)
    await pr_open(
        meridian_store,
        tdd_id,
        "WO-2",
        verdict="passes",
        verdict_sha="h0",
        finding=None,
        brief_sha=None,
    )
    assert await meridian_store.take_waiting(2) is None


async def test_no_brief_again_for_a_briefed_head(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, verdict="passes", finding=None, brief_sha=None)
    assert await meridian_store.change_run(run, "pr_open", "pr_open", None, brief_sha="h1")
    assert await meridian_store.take_waiting(2) is None


async def test_a_failed_brief_is_not_tried_again_on_its_head(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, verdict="passes", finding=None, brief_sha=None)
    await meridian_store.add_event(run, failed_brief())
    assert await meridian_store.take_waiting(2) is None
    assert await meridian_store.change_run(
        run, "pr_open", "pr_open", None, head_sha="h2", verdict_sha="h2", pr_review_sha="h2"
    )
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state) == (run, "pr_brief")


async def test_a_failed_brief_does_not_stop_the_gate_only_pass(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await pr_open(meridian_store, tdd_id, repo_id=repo, finding=None, brief_sha=None)
    await meridian_store.add_event(run, failed_brief())
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 0)


async def test_the_review_comes_before_the_brief(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(
        meridian_store, tdd_id, verdict="passes", finding=None, pr_review_sha=None, brief_sha=None
    )
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state) == (run, "pr_review")


async def test_the_brief_holds_a_slot(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    await pr_open(meridian_store, tdd_id, "WO-1", verdict="passes", finding=None, brief_sha=None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and taken.state == "pr_brief"
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-2")])
    assert await meridian_store.take_waiting(1) is None


async def test_a_stop_puts_pr_brief_back_to_pr_open(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, verdict="passes", finding=None, brief_sha=None)
    assert await meridian_store.take_waiting(1) is not None
    assert await meridian_store.interrupt_runs("x") == 1
    got = await meridian_store.dev_run(run)
    assert got is not None and (got.state, got.stop_reason, got.ended_at) == ("pr_open", None, None)
    assert [(e.kind, e.detail) for e in await meridian_store.dev_events(run)][-1] == (
        "interrupted", {"reason": "x"}
    )  # fmt: skip


async def test_brief_due_is_the_store_rule(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    due = await pr_open(
        meridian_store, tdd_id, "WO-1", verdict="passes", finding=None, brief_sha=None
    )
    not_due = await pr_open(
        meridian_store, tdd_id, "WO-2", verdict="checking", finding=None, brief_sha=None
    )
    assert await meridian_store.brief_due(due) is True
    assert await meridian_store.brief_due(not_due) is False


@pytest.mark.fresh_schema
async def test_the_rollback_of_0044_is_refused_while_a_run_is_in_pr_brief(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [one] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    assert await meridian_store.change_run(one.id, "waiting", "pr_brief", None)
    with pytest.raises(Exception, match="pr_brief"):
        await asyncio.to_thread(_migrate_0044, meridian_store, "rollback")
    assert await meridian_store.change_run(one.id, "pr_brief", "closed", None)
    await asyncio.to_thread(_migrate_0044, meridian_store, "rollback")
    with pytest.raises(UndefinedColumn):
        await meridian_store.dev_run(one.id)
    await asyncio.to_thread(_migrate_0044, meridian_store, "apply")
    assert await meridian_store.change_run(one.id, "closed", "closed", None, brief_sha="a")


AGAIN = NewEvent("user:owner", "again", "h1")


async def test_an_asked_run_at_the_cap_gets_one_round(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, rounds_post=5)
    await meridian_store.ask_round(run, AGAIN)
    [*_, event] = await meridian_store.dev_events(run)
    assert (event.actor, event.kind, event.sha) == ("user:owner", "again", "h1")
    got = await meridian_store.dev_run(run)
    assert got is not None and (got.state, got.asked) == ("pr_open", True)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None
    assert (taken.id, taken.state, taken.rounds_post, taken.asked) == (run, "fixing", 6, False)
    # the verdict is on the head and the finding is still open: one ask, one round
    assert await meridian_store.change_run(run, "fixing", "pr_open", None)
    assert await meridian_store.take_waiting(1) is None


NOTE = NewFinding("owner", "important", "Say basket")
DECIDED = NewFinding("decision", "important", "no retry", detail={"decision_id": str(uuid4())})
SENT_BACK = replace(DECIDED, detail=DECIDED.detail | {"refused": True})


@pytest.mark.parametrize(
    ("rounds", "left", "asks"),
    [
        (3, NOTE, False),
        (3, SENT_BACK, False),
        (4, None, False),
        (4, DECIDED, False),
        (4, NOTE, True),
        (4, SENT_BACK, True),
        (5, None, True),
    ],
)
async def test_a_restart_during_a_round_at_the_cap_keeps_its_ask(
    meridian_store: MeridianStore, tdd_id: UUID, rounds: int, left: NewFinding | None, asks: bool
) -> None:
    run = await pr_open(meridian_store, tdd_id, rounds_post=rounds)
    if left:
        await meridian_store.add_findings(
            run, [left], round=rounds, sha="h1", actor="human:owner", stage="pr"
        )
    await meridian_store.ask_round(run, None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.rounds_post, taken.asked) == (rounds + 1, False)
    assert await meridian_store.interrupt_runs("restart") == 1
    got = await meridian_store.dev_run(run)
    assert got is not None and (got.state, got.asked) == ("pr_open", asks)
    assert await meridian_store.fix_due(run) is (asks or rounds + 1 < 5)


async def test_an_asked_run_with_no_finding_is_taken_once_and_counts_no_round(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await pr_open(meridian_store, tdd_id, repo_id=repo, finding=None, rounds_post=5)
    failed = NewEvent("meridian", "failed", "h1", {"round": None, "reason": "no gitleaks"})
    await meridian_store.add_event(run, failed)
    assert await meridian_store.take_waiting(1) is None
    await meridian_store.ask_round(run, None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None
    assert (taken.id, taken.state, taken.rounds_post, taken.asked) == (run, "fixing", 5, False)
    assert await meridian_store.change_run(run, "fixing", "pr_open", failed)
    assert await meridian_store.take_waiting(1) is None


async def test_a_note_during_a_round_is_due_after_it(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, rounds_post=4)
    assert await meridian_store.take_waiting(1) is not None  # round 5
    await meridian_store.ask_round(run, None)
    assert await meridian_store.take_waiting(2) is None  # the round goes on
    assert await meridian_store.change_run(run, "fixing", "pr_open", None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 6)


async def test_an_asked_run_that_passes_is_not_taken(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, verdict="passes", finding=None)
    await meridian_store.ask_round(run, None)
    assert await meridian_store.take_waiting(1) is None
    old = await pr_open(meridian_store, tdd_id, "WO-2", verdict_sha="h0")
    await meridian_store.ask_round(old, None)
    assert await meridian_store.take_waiting(1) is None  # no verdict on its head yet


async def test_an_asked_run_is_due_for_its_round_before_its_brief(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id, rounds_post=5, brief_sha=None)
    assert await meridian_store.brief_due(run)
    await meridian_store.ask_round(run, None)
    assert not await meridian_store.brief_due(run)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state, taken.rounds_post) == (run, "fixing", 6)


@pytest.mark.parametrize("state", ["pr_review", "pr_brief"])
async def test_a_review_or_a_brief_keeps_the_ask(
    meridian_store: MeridianStore, tdd_id: UUID, state: str
) -> None:
    run = await pr_open(
        meridian_store, tdd_id, verdict="has_issues" if state == "pr_review" else "passes",
        rounds_post=5, pr_review_sha=None if state == "pr_review" else "h1", brief_sha=None,
    )  # fmt: skip
    await meridian_store.ask_round(run, None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None
    assert (taken.id, taken.state, taken.rounds_post, taken.asked) == (run, state, 5, True)


async def test_fix_due_is_the_takers_rule(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    due = await pr_open(meridian_store, tdd_id, "WO-1")
    capped = await pr_open(meridian_store, tdd_id, "WO-2", rounds_post=5)
    assert await meridian_store.fix_due(due) is True
    assert await meridian_store.fix_due(capped) is False
    await meridian_store.ask_round(capped, None)
    assert await meridian_store.fix_due(capped) is True
    assert await meridian_store.take_waiting(1) is not None
    assert await meridian_store.fix_due(due) is False  # its round goes on


@pytest.mark.fresh_schema
async def test_migration_0045_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0045-dev-asked")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    [one] = await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedColumn):  # the select list names the dropped column
        await meridian_store.dev_run(one.id)
    await asyncio.to_thread(run, "apply")
    got = await meridian_store.dev_run(one.id)
    assert got is not None and got.asked is False


async def asked_check(
    store: MeridianStore, tdd_id: UUID, work_order: str = "WO-1", **kw: object
) -> UUID:
    run = await pr_open(store, tdd_id, work_order, **kw)  # type: ignore[arg-type]
    await store.ask_decision_check(run, {})
    return run


async def test_ask_decision_check_writes_what_was_tried_and_the_ask(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await pr_open(meridian_store, tdd_id)
    [finding] = await meridian_store.findings(run)
    await meridian_store.ask_decision_check(run, {finding.id: ["d1", "d2"]})
    [found] = await meridian_store.findings(run)
    assert found.detail["tried"] == ["d1", "d2"]
    got = await meridian_store.dev_run(run)
    assert got is not None and got.check_asked is True and got.decisions_sha is None


async def test_take_gives_the_decision_check_before_a_fix_round(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await asked_check(meridian_store, tdd_id)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and (taken.id, taken.state) == (run, "pr_decisions")
    assert await meridian_store.take_waiting(2) is None  # the check holds a slot, nothing else due
    assert await meridian_store.change_run(run, "pr_decisions", "pr_open", None)
    again = await meridian_store.take_waiting(1)
    assert again is not None and (again.state, again.rounds_post) == ("fixing", 1)


async def test_an_asked_check_waits_for_the_pr_review(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await asked_check(meridian_store, tdd_id, pr_review_sha=None)
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and (taken.id, taken.state, taken.check_asked) == (
        run, "pr_review", True
    )  # fmt: skip
    assert await meridian_store.change_run(run, "pr_review", "pr_open", None, pr_review_sha="h1")
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and taken.state == "pr_decisions"


async def test_the_check_keeps_rounds_post_and_clears_the_ask(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    run = await asked_check(meridian_store, tdd_id, rounds_post=3)
    await meridian_store.ask_round(run, None)
    taken = await meridian_store.take_waiting(1)
    assert taken is not None
    assert (taken.state, taken.rounds_post, taken.check_asked, taken.asked) == (
        "pr_decisions", 3, False, True
    )  # fmt: skip


async def test_interrupt_asks_the_check_again(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    run = await asked_check(meridian_store, tdd_id)
    assert await meridian_store.take_waiting(1) is not None
    assert await meridian_store.interrupt_runs("restart") == 1
    got = await meridian_store.dev_run(run)
    assert got is not None and (got.state, got.stop_reason, got.check_asked) == (
        "pr_open", None, True
    )  # fmt: skip
    taken = await meridian_store.take_waiting(1)
    assert taken is not None and taken.state == "pr_decisions"


async def test_a_failed_check_is_not_a_failed_gate_pass(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo = await no_ci_repo(meridian_store)
    run = await asked_check(meridian_store, tdd_id, repo_id=repo, finding=None)
    assert await meridian_store.take_waiting(1) is not None
    failed = NewEvent("meridian", "failed", "h1", {"decisions": True, "reason": "no answer"})
    assert await meridian_store.change_run(run, "pr_decisions", "pr_open", failed)
    taken = await meridian_store.take_waiting(1)  # the gate-only pass of the head is still due
    assert taken is not None and (taken.id, taken.state) == (run, "fixing")


async def test_no_brief_while_a_check_is_asked(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    run = await asked_check(meridian_store, tdd_id, verdict="passes", finding=None, brief_sha=None)
    assert await meridian_store.brief_due(run) is False
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and taken.state == "pr_decisions"
    assert await meridian_store.change_run(run, "pr_decisions", "pr_open", None)
    assert await meridian_store.brief_due(run) is True
    taken = await meridian_store.take_waiting(2)
    assert taken is not None and taken.state == "pr_brief"


def _migrate_0053(store: MeridianStore, action: str) -> None:
    backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
    last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0053-decision-check")
    with backend.lock():
        if action == "rollback":
            backend.rollback_migrations(backend.to_rollback(last))
        else:
            backend.apply_migrations(backend.to_apply(last))


@pytest.mark.fresh_schema
async def test_the_rollback_of_0053_is_refused_while_a_run_or_a_finding_uses_it(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    [one, two] = await meridian_store.start_development(
        tdd_id, 1, [new_run("WO-1"), new_run("WO-2")]
    )
    assert await meridian_store.change_run(one.id, "waiting", "pr_decisions", None)
    with pytest.raises(Exception, match="pr_decisions"):
        await asyncio.to_thread(_migrate_0053, meridian_store, "rollback")
    assert await meridian_store.change_run(one.id, "pr_decisions", "closed", None)
    [finding] = await meridian_store.add_findings(
        two.id, [NewFinding("decision", "important", "x")], round=0, sha="h1", actor="meridian"
    )
    await meridian_store.set_finding(finding.id, "deferred")
    with pytest.raises(Exception, match="deferred"):
        await asyncio.to_thread(_migrate_0053, meridian_store, "rollback")
    await meridian_store.set_finding(finding.id, "dropped")
    await asyncio.to_thread(_migrate_0053, meridian_store, "rollback")
    with pytest.raises(UndefinedColumn):
        await meridian_store.dev_run(one.id)
    with pytest.raises(CheckViolation):
        await meridian_store.set_finding(finding.id, "deferred")
    await asyncio.to_thread(_migrate_0053, meridian_store, "apply")
    await meridian_store.set_finding(finding.id, "deferred")
    got = await meridian_store.dev_run(one.id)
    assert got is not None and (got.decisions_sha, got.check_asked) == (None, False)


async def test_one_start_check_waits_or_runs_for_a_tdd_and_repo(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    other = await make_tdd(meridian_store, "Other")
    await meridian_store.start_development(other, 1, [new_run("WO-1")])
    repo = uuid4()
    assert await meridian_store.start_checks(tdd_id) == []
    first = await meridian_store.add_start_check(tdd_id, repo, "meridian")
    assert first is not None
    assert (first.tdd_id, first.repo_id, first.state, first.actor) == (
        tdd_id, repo, "waiting", "meridian",
    )  # fmt: skip
    assert (first.sha, first.reason, first.output) == (None, None, "")
    assert (first.skipped_by, first.started_at, first.ended_at) == (None, None, None)
    assert await meridian_store.add_start_check(tdd_id, repo, "meridian") is None  # one waits
    second = await meridian_store.add_start_check(tdd_id, uuid4(), "meridian")  # another repo
    assert second is not None
    assert await meridian_store.add_start_check(other, repo, "meridian") is not None  # another TDD
    assert await meridian_store.start_checks(tdd_id) == [first, second]  # oldest first

    taken = await meridian_store.take_start_check()
    assert taken is not None and (taken.id, taken.state) == (first.id, "running")
    assert taken.started_at is not None
    assert await meridian_store.add_start_check(tdd_id, repo, "meridian") is None  # one runs
    assert await meridian_store.take_start_check() is None  # one at a time in the store

    await meridian_store.end_start_check(
        first.id, "red", sha="abc", reason="exit 1", output="boom\nbang"
    )
    [ended, _] = await meridian_store.start_checks(tdd_id)
    assert (ended.state, ended.sha, ended.reason, ended.output) == (
        "red", "abc", "exit 1", "boom\nbang",
    )  # fmt: skip
    assert ended.ended_at is not None
    assert await meridian_store.add_start_check(tdd_id, repo, "human:op") is not None


async def test_a_paused_tdd_gives_no_start_check(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    check = await meridian_store.add_start_check(tdd_id, uuid4(), "meridian")
    assert check is not None
    await meridian_store.set_paused(tdd_id, True)
    assert await meridian_store.take_start_check() is None
    await meridian_store.set_paused(tdd_id, False)
    taken = await meridian_store.take_start_check()
    assert taken is not None and taken.id == check.id


async def test_two_takes_at_the_same_time_give_one_start_check(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    for _ in range(2):
        assert await meridian_store.add_start_check(tdd_id, uuid4(), "meridian") is not None
    taken = await asyncio.gather(*(meridian_store.take_start_check() for _ in range(6)))
    assert len([t for t in taken if t is not None]) == 1


async def test_only_a_red_start_check_is_skipped(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    check = await meridian_store.add_start_check(tdd_id, uuid4(), "meridian")
    assert check is not None
    assert not await meridian_store.skip_start_check(check.id, "human:op")  # waiting
    await meridian_store.end_start_check(check.id, "passed", sha="abc", reason="r", output="o")
    assert await meridian_store.start_checks(tdd_id) == [check]  # only a running one ends
    await meridian_store.take_start_check()
    assert not await meridian_store.skip_start_check(check.id, "human:op")  # running
    await meridian_store.end_start_check(check.id, "red", sha=None, reason="no clone", output="")
    assert await meridian_store.skip_start_check(check.id, "human:op")
    [skipped] = await meridian_store.start_checks(tdd_id)
    assert (skipped.state, skipped.skipped_by, skipped.reason) == (
        "skipped", "human:op", "no clone",
    )  # fmt: skip
    assert not await meridian_store.skip_start_check(check.id, "human:op")  # skipped
    assert not await meridian_store.skip_start_check(uuid4(), "human:op")


async def test_interrupt_runs_interrupts_the_running_start_check(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.take_waiting(5)
    first = await meridian_store.add_start_check(tdd_id, uuid4(), "meridian")
    second = await meridian_store.add_start_check(tdd_id, uuid4(), "meridian")
    assert first is not None and second is not None
    await meridian_store.take_start_check()
    assert await meridian_store.interrupt_runs("restart") == 1  # the count is that of the runs
    [a, b] = await meridian_store.start_checks(tdd_id)
    assert (a.state, b.state) == ("interrupted", "waiting")
    assert a.ended_at is not None
    taken = await meridian_store.take_start_check()
    assert taken is not None and taken.id == second.id


@pytest.mark.fresh_schema
async def test_migration_0060_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0060-start-check")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    await meridian_store.start_development(tdd_id, 1, [new_run("WO-1")])
    await meridian_store.add_start_check(tdd_id, uuid4(), "meridian")
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedTable):
        await meridian_store.start_checks(tdd_id)
    with pytest.raises(UndefinedColumn):
        await meridian_store.repos()
    await asyncio.to_thread(run, "apply")
    assert await meridian_store.start_checks(tdd_id) == []
    assert await meridian_store.repos() == []


async def test_merged_tests_reads_only_the_merged_runs_of_the_repo(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    repo, other_tdd = uuid4(), await make_tdd(meridian_store, "Other")

    async def make(tdd: UUID, order: str, repo_id: UUID, day: int | None, report: object) -> UUID:
        [run] = await meridian_store.start_development(
            tdd, 1, [replace(new_run(order), repo_id=repo_id)]
        )
        at = None if day is None else datetime(2026, 12, day, tzinfo=UTC)
        state = "pr_open" if day is None else "merged"
        assert await meridian_store.change_run(
            run.id, "waiting", state, None, report=report, merged_at=at
        )
        return run.id

    tests = [{"scenario": "IS-1"}]
    late = await make(tdd_id, "WO-1", repo, 2, {"tests": tests})
    early = await make(other_tdd, "WO-1", repo, 1, {"summary": "no tests list"})
    await make(tdd_id, "WO-2", uuid4(), 1, {"tests": tests})
    await make(tdd_id, "WO-3", repo, None, {"tests": tests})
    for result in ("held", "proves"):
        event = NewEvent("meridian", "earlier_tests", detail={"results": [{"result": result}]})
        await meridian_store.add_event(late, event)

    found = await meridian_store.merged_tests(repo)
    assert [(m.run_id, m.tests, m.places) for m in found] == [
        (early, [], []),
        (late, tests, [{"result": "proves"}]),
    ]
    assert found[1].merged_at == datetime(2026, 12, 2, tzinfo=UTC)
    assert (found[1].component, found[1].plan_id) == (
        "orders",
        (await meridian_store.dev_run(late)).plan_id,
    )  # type: ignore[union-attr]
