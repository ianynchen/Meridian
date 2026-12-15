"""`sync_findings` and `record_answers`: the rules for findings that both loops share (the loop
before the PR and the PR poll)."""

from dataclasses import replace
from uuid import UUID

import pytest
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.development.coding import FixOutcome
from meridian.application.development.findings import record_answers, sync_findings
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


async def disputed(store: MeridianStore, run_id: UUID) -> None:
    [f] = await store.add_findings(run_id, [CI], round=0, sha="h1", actor="meridian", stage="pr")
    await store.set_finding(f.id, "disputed", dispute="it fails on main too")


async def test_a_settled_check_closes_its_disputed_finding(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    await disputed(meridian_store, run_id)
    for found in ([CI], []):  # still given: it stays the owner's
        await sync_findings(
            meridian_store, run_id, found, is_ci, head="h1", round=0, stage="pr", settled=True
        )
        [row] = await rows(meridian_store, run_id)
        assert (row.state, row.closed_sha) == (("disputed", None) if found else ("fixed", "h1"))


async def test_without_settled_a_disputed_finding_stays(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    await disputed(meridian_store, run_id)
    await sync_findings(meridian_store, run_id, [], is_ci, head="h1", round=0, stage="pr")
    [row] = await rows(meridian_store, run_id)
    assert row.state == "disputed"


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


async def three(store: MeridianStore, run_id: UUID) -> list[FindingRow]:
    """A reviewer finding to fix, a `ci` finding and a reviewer finding to dispute."""
    review = [NewFinding("reviewer", "important", "S1"), NewFinding("reviewer", "important", "S2")]
    [r1, r2] = await store.add_findings(run_id, review, round=1, sha="h1", actor="agent:opus")
    [c1] = await store.add_findings(run_id, [CI], round=1, sha="h1", actor="meridian")
    return [r1, c1, r2]


async def test_record_answers_fixed_and_disputed(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    r1, c1, r2 = await three(meridian_store, run_id)
    asked: list[tuple[UUID, str]] = []

    async def answer(f: FindingRow, text: str) -> tuple[bool, str, str]:
        asked.append((f.id, text))
        return False, "still wrong", "agent:opus"

    outcome = FixOutcome(
        {r1.id: ("fixed", "abc1234"), c1.id: ("disputed", "flaky"), r2.id: ("disputed", "no")},
        None,
    )
    fixed = await record_answers(
        meridian_store, run_id, outcome, [r1, c1, r2], "h2", actor="agent:sonnet", round=2,
        clean=lambda s: f"<{s}>", answer=answer,
    )  # fmt: skip
    assert fixed == {r1.id}
    assert asked == [(r2.id, "<no>")]  # no reviewer answers a dispute of a finding of code
    states = {r.id: (r.state, r.dispute, r.answer) for r in await rows(meridian_store, run_id)}
    assert states == {
        r1.id: ("open", None, None),  # the re-review closes it
        c1.id: ("disputed", "<flaky>", None),
        r2.id: ("dispute_rejected", "<no>", "<still wrong>"),
    }
    events = [
        (e.actor, e.kind, e.sha, dict(e.detail))
        for e in await meridian_store.dev_events(run_id)
        if e.kind in ("fix", "dispute", "dispute_answer")
    ]
    assert events == [
        ("agent:sonnet", "fix", "h2", {"finding": str(r1.id), "round": 2, "commit": "<abc1234>"}),
        ("agent:sonnet", "dispute", "h2", {"finding": str(c1.id), "round": 2, "evidence": "<flaky>"}),
        ("agent:sonnet", "dispute", "h2", {"finding": str(r2.id), "round": 2, "evidence": "<no>"}),
        ("agent:opus", "dispute_answer", "h2",
         {"finding": str(r2.id), "round": 2, "accepted": False, "reason": "<still wrong>"}),
    ]  # fmt: skip


async def test_record_answers_without_a_reviewer_sends_every_dispute_to_the_owner(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    r1, c1, r2 = await three(meridian_store, run_id)
    outcome = FixOutcome({c1.id: ("disputed", "flaky"), r2.id: ("disputed", "no")}, None)
    fixed = await record_answers(
        meridian_store, run_id, outcome, [r1, c1, r2], "h2", actor="agent:sonnet", round=1,
        clean=str.strip, answer=None,
    )  # fmt: skip
    assert fixed == set()
    states = {r.id: r.state for r in await rows(meridian_store, run_id)}
    assert states == {r1.id: "open", c1.id: "disputed", r2.id: "disputed"}
    kinds = [e.kind for e in await meridian_store.dev_events(run_id)]
    assert "dispute_answer" not in kinds and kinds.count("dispute") == 2


async def test_sync_refresh_gives_a_kept_finding_the_new_detail(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    job = NewFinding("ci", "important", "The CI job test / unit failed", detail={"log": "A"})
    await sync_findings(meridian_store, run_id, [job], is_ci, head="h1", round=0, stage="pr")
    again = NewFinding("ci", "important", "The CI job test / unit failed", detail={"log": "B"})
    # the loop before the PR keeps the first detail
    await sync_findings(meridian_store, run_id, [again], is_ci, head="h2", round=1, stage="pre_pr")
    [row] = await rows(meridian_store, run_id)
    assert row.detail == {"log": "A"}
    await sync_findings(
        meridian_store, run_id, [again], is_ci, head="h2", round=1, stage="pr", refresh=True
    )
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.detail) == ("open", {"log": "B"})


async def test_sync_refresh_gives_a_disputed_finding_the_new_detail(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    await disputed(meridian_store, run_id)
    again = replace(CI, detail={"log": "B"})
    await sync_findings(
        meridian_store, run_id, [again], is_ci, head="h2", round=0, stage="pr", refresh=True,
        settled=True,
    )  # fmt: skip
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.detail, row.dispute) == (
        "disputed", {"log": "B"}, "it fails on main too",
    )  # fmt: skip


async def test_sync_refresh_keeps_a_retried_log_that_is_still_missing(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    missing = {"url": "u", "log": "The log is not available."}
    job = NewFinding("ci", "important", "The CI job test / unit failed", detail=missing)
    await sync_findings(meridian_store, run_id, [job], is_ci, head="h1", round=0, stage="pr")
    [row] = await rows(meridian_store, run_id)
    await meridian_store.set_finding_detail(row.id, {**missing, "retried": True})
    await sync_findings(
        meridian_store, run_id, [job], is_ci, head="h1", round=0, stage="pr", refresh=True
    )
    [row] = await rows(meridian_store, run_id)
    assert row.detail == {**missing, "retried": True}


async def test_a_dispute_of_a_lens_finding_goes_to_the_answer(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    [f] = await meridian_store.add_findings(
        run_id, [NewFinding("reviewer:security", "important", "S")], round=1, sha="h1",
        actor="agent:opus",
    )  # fmt: skip

    async def answer(f: FindingRow, text: str) -> tuple[bool, str, str]:
        return False, "no", "agent:opus"

    await record_answers(
        meridian_store, run_id, FixOutcome({f.id: ("disputed", "x")}, None), [f], "h2",
        actor="agent:sonnet", round=2, clean=lambda s: s, answer=answer,
    )  # fmt: skip
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.answer) == ("dispute_rejected", "no")
    kinds = [e.kind for e in await meridian_store.dev_events(run_id)]
    assert "dispute_answer" in kinds
