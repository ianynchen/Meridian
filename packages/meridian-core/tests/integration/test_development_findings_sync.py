"""`sync_findings` and `record_answers`: the rules for findings that both loops share (the loop
before the PR and the PR poll)."""

from dataclasses import replace
from typing import Literal
from uuid import UUID

import pytest
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.development.findings import record_answers, sync_findings
from meridian.application.development.ports import (
    PLANTED_BUG,
    PROOF_COMMAND,
    RED_PROOF,
    FindingRow,
    FindingState,
    NewFinding,
)
from meridian.application.development.report import FixOutcome

CI = NewFinding("ci", "important", "The job test failed", quote="boom")


def is_ci(source: str) -> bool:
    return source == "ci"


def is_gate(source: str) -> bool:
    return source.startswith("gate:")


def proof(source: str, command: str) -> NewFinding:
    """A finding of the red proof step, as the gate gives it for `command`."""
    detail = {"scenario": "SC-1", "name": "test_a", "command": command}
    return NewFinding(source, "important", f"`{command}` is wrong", path="t.py", detail=detail)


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


async def test_the_reviewer_answers_the_dispute_of_a_decision_finding(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    [f] = await meridian_store.add_findings(
        run_id, [NewFinding("decision", "important", "no retry")], round=0, sha="h1", actor="a"
    )

    async def answer(f: FindingRow, text: str) -> tuple[bool, str, str]:
        return False, "only a person permits it", "agent:opus"

    outcome = FixOutcome({f.id: ("disputed", "a one-off import")}, None)
    await record_answers(
        meridian_store, run_id, outcome, [f], "h2", actor="agent:sonnet", round=1,
        clean=str.strip, answer=answer,
    )  # fmt: skip
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.answer) == ("dispute_rejected", "only a person permits it")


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


async def test_a_finding_for_the_other_agent_stays_open_with_the_reason(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    red = NewFinding("gate:check", "important", "`make check` failed\nA", detail={"scenario": "S"})
    [f] = await meridian_store.add_findings(run_id, [red], round=1, sha="h1", actor="meridian")
    outcome = FixOutcome({f.id: ("other_agent", "a line of the test")}, None)
    fixed = await record_answers(
        meridian_store, run_id, outcome, [f], "h2", actor="agent:sonnet", round=1,
        clean=lambda s: f"<{s}>", answer=None, other="tester",
    )  # fmt: skip
    handed = {"taker": "tester", "handed_over": "<a line of the test>"}
    [row] = await rows(meridian_store, run_id)
    assert (fixed, row.state, row.dispute) == (set(), "open", None)
    assert row.detail == {"scenario": "S"} | handed

    # its check gives a new text before that agent answers
    again = NewFinding("gate:check", "important", "`make check` failed\nB")
    await sync_findings(
        meridian_store, run_id, [again], is_gate, head="h3", round=2, stage="pre_pr"
    )
    [row] = await rows(meridian_store, run_id)
    assert (row.scenario, row.detail) == ("`make check` failed\nB", handed)

    # its answer `fixed` ends the hand-over; what stays says that there was one
    outcome = FixOutcome({row.id: ("fixed", "abc1234")}, None)
    await record_answers(
        meridian_store, run_id, outcome, [row], "h4", actor="agent:sonnet", round=2,
        clean=str, answer=None, other="corrector",
    )  # fmt: skip
    await sync_findings(
        meridian_store, run_id, [again], is_gate, head="h4", round=2, stage="pre_pr"
    )
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.detail) == ("open", {"handed_over": handed["handed_over"]})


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
    await meridian_store.set_finding_detail(row.id, row.scenario, {**missing, "retried": True})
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


@pytest.mark.parametrize("stage", ["pre_pr", "pr"])
@pytest.mark.parametrize("state", ["open", "disputed"])
async def test_a_known_gate_finding_takes_the_text_and_the_detail_of_the_last_gate(
    meridian_store: MeridianStore, run_id: UUID, stage: Literal["pre_pr", "pr"],
    state: FindingState,
) -> None:  # fmt: skip
    check = NewFinding("gate:check", "important", "`make check` failed (exit 1):\n1 failed")
    first = [proof(PROOF_COMMAND, "pytst"), check]
    await sync_findings(meridian_store, run_id, first, is_gate, head="h1", round=0, stage=stage)
    for f in await rows(meridian_store, run_id):
        await meridian_store.set_finding(f.id, state)
    # another wrong command; another output under the same first line
    again = [
        proof(PROOF_COMMAND, "pyttest"),
        replace(check, scenario="`make check` failed (exit 1):\n2 failed"),
    ]
    new, _ = await sync_findings(
        meridian_store, run_id, again, is_gate, head="h2", round=1, stage=stage
    )
    assert new == []
    now = await rows(meridian_store, run_id)
    assert {(f.scenario, f.detail.get("command"), f.state) for f in now} == {
        (f.scenario, f.detail.get("command"), state) for f in again
    }


@pytest.mark.parametrize("state", ["dispute_accepted", "dispute_rejected"])
async def test_an_answered_dispute_is_not_raised_again(
    meridian_store: MeridianStore, run_id: UUID, state: FindingState
) -> None:
    first = proof(RED_PROOF, "pytest a")
    [f] = await meridian_store.add_findings(run_id, [first], round=0, sha="h1", actor="meridian")
    await meridian_store.set_finding(f.id, state, dispute="a refactor", answer="R1 says so")
    answered = await rows(meridian_store, run_id)
    again = [proof(RED_PROOF, "pytest b")]
    new, _ = await sync_findings(
        meridian_store, run_id, again, is_gate, head="h2", round=1, stage="pr", refresh=True,
        settled=True,
    )  # fmt: skip
    assert new == []
    assert await rows(meridian_store, run_id) == answered  # the answer is for the first text


@pytest.mark.parametrize(
    ("state", "after"),
    [("dispute_rejected", ("fixed", "h2")), ("dispute_accepted", ("dispute_accepted", None))],
)
async def test_a_rejected_dispute_is_fixed_when_the_check_no_longer_gives_it(
    meridian_store: MeridianStore, run_id: UUID, state: FindingState,
    after: tuple[FindingState, str | None],
) -> None:  # fmt: skip
    first = proof(RED_PROOF, "pytest a")
    [f] = await meridian_store.add_findings(run_id, [first], round=0, sha="h1", actor="meridian")
    await meridian_store.set_finding(f.id, state)
    await sync_findings(meridian_store, run_id, [], is_gate, head="h2", round=1, stage="pre_pr")
    [row] = await rows(meridian_store, run_id)
    assert (row.state, row.closed_sha) == after


async def test_the_reviewer_answers_only_the_disputes_that_the_change_decides(
    meridian_store: MeridianStore, run_id: UUID
) -> None:
    found = [
        proof(RED_PROOF, "a"), proof(PROOF_COMMAND, "a"), NewFinding("gate:check", "important", "S"),
        replace(PLANTED, detail={"not_tried": "the time limit"}),
    ]  # fmt: skip
    todo = await meridian_store.add_findings(run_id, found, round=1, sha="h1", actor="meridian")

    async def answer(f: FindingRow, text: str) -> tuple[bool, str, str]:
        return True, "R1 moves it", "agent:opus"

    outcome = FixOutcome({f.id: ("disputed", "a refactor") for f in todo}, None)
    await record_answers(
        meridian_store, run_id, outcome, todo, "h2", actor="agent:sonnet", round=1,
        clean=lambda s: s, answer=answer,
    )  # fmt: skip
    assert {f.source: (f.state, f.answer) for f in await rows(meridian_store, run_id)} == {
        RED_PROOF: ("dispute_accepted", "R1 moves it"), PROOF_COMMAND: ("disputed", None),
        "gate:check": ("disputed", None), PLANTED_BUG: ("dispute_accepted", "R1 moves it"),
    }  # fmt: skip


PLANTED = NewFinding(PLANTED_BUG, "important", "no test failed", path="a.py", line=1, quote="x")


@pytest.mark.parametrize("closes", [True, False])
@pytest.mark.parametrize("state", ["open", "disputed", "dispute_rejected"])
async def test_a_finding_that_was_not_tried_again_keeps_its_state_and_says_why(
    meridian_store: MeridianStore, run_id: UUID, state: FindingState, closes: bool
) -> None:
    [f] = await meridian_store.add_findings(run_id, [PLANTED], round=0, sha="h1", actor="meridian")
    await meridian_store.set_finding(f.id, state)
    closing: list[UUID] | None = None if closes else []

    async def sync(found: list[NewFinding], keep: dict[UUID, str]) -> tuple[FindingRow, set[UUID]]:
        _, read = await sync_findings(
            meridian_store, run_id, found, is_gate, head="h2", round=1, stage="pr", settled=True,
            closing=closing, keep=keep,
        )  # fmt: skip
        [row] = await rows(meridian_store, run_id)
        return row, read

    for why in ("the checks fail", "the time limit"):  # a new reason replaces the old one
        row, read = await sync([], {f.id: why})
        assert (row.state, row.closed_sha, read) == (state, None, set())
        assert row.scenario == f"no test failed\nNot tried again: {why}"
        assert row.detail == {"not_tried": why}
    assert not closing
    # tried again: the reason goes, also from one whose dispute was answered
    row, read = await sync([PLANTED], {})
    assert (row.state, row.scenario, row.detail) == (state, "no test failed", {})
    assert read == {f.id}
    await sync([], {f.id: "the time limit"})
    row, _ = await sync([], {})
    assert (row.scenario, row.detail) == ("no test failed", {})
    assert (row.state, closing) == (("fixed", None) if closes else (state, [f.id]))
