"""`DecisionFindings`: the answer of the decision check becomes findings, or closes them
(MERIDIAN-223)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Literal
from uuid import UUID

import pytest
from binnacle_core import DeclaredPartialReplacement
from test_decision_links import change, get, make
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_development_store import make_tdd, new_run
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.decisions.for_run import decision_line
from meridian.application.decisions.links import DecisionLinks, LinkedDecision
from meridian.application.development.decisioncheck import (
    CheckAnswer,
    DecisionResult,
    Difference,
    EarlierVerdict,
)
from meridian.application.development.decisionfindings import DecisionFindings
from meridian.application.development.ports import FindingRow, FindingState, NewFinding


class Setup:
    """One run and one decision, `rule`."""

    def __init__(self, world: World, run_id: UUID, rule: UUID) -> None:
        self.world, self.run_id, self.rule = world, run_id, rule
        self.links = DecisionLinks(world.store)
        self.findings = DecisionFindings(
            world.meridian, self.links, lambda t: t.replace("/Users/me", "<path>")
        )

    async def linked(self, *ids: UUID) -> list[LinkedDecision]:
        return await self.links.among(await get(self.world, *(ids or (self.rule,))))

    async def apply(
        self,
        answer: CheckAnswer,
        *ids: UUID,
        head: str = "h2",
        stage: Literal["pre_pr", "pr"] = "pre_pr",
    ) -> None:
        await self.findings.apply(
            self.run_id, answer, await self.linked(*ids), head=head, round=1, stage=stage,
            actor="agent:opus", full=True,
        )  # fmt: skip

    async def rows(self) -> list[FindingRow]:
        return await self.world.meridian.findings(self.run_id)

    async def raised(self, state: FindingState = "open", **detail: object) -> FindingRow:
        """A finding of `rule` that an earlier check raised, now in `state`."""
        await self.apply(answer(self.rule, difference(self.rule)), head="h1")
        row = (await self.rows())[-1]
        await self.world.meridian.set_finding(row.id, state)
        if detail:
            await self.world.meridian.set_finding_detail(
                row.id, row.scenario, {**row.detail, **detail}
            )
        return next(r for r in await self.rows() if r.id == row.id)


def difference(decision: UUID, same_as: UUID | None = None) -> Difference:
    return Difference(decision, "store.py", 88, "    call()", "stops at /Users/me/x", same_as)


def answer(
    decision: UUID, *differences: Difference, earlier: dict[UUID, EarlierVerdict] | None = None
) -> CheckAnswer:
    result = DecisionResult(
        decision, "not_obeyed" if differences else "obeyed", "store.py", 88, "at /Users/me/y"
    )
    return CheckAnswer([result], list(differences), earlier or {})


@pytest.fixture
async def setup(world: World) -> Setup:
    [run] = await world.meridian.start_development(
        await make_tdd(world.meridian), 1, [new_run("WO-1")]
    )
    return Setup(world, run.id, await make(world, "Retry 3 times"))


async def test_a_new_difference_is_a_finding(setup: Setup) -> None:
    extra = await make(setup.world, "Not for imports", supplements=[setup.rule])
    await setup.apply(answer(setup.rule, difference(setup.rule)), setup.rule, extra, stage="pr")
    [row] = await setup.rows()
    assert (row.source, row.severity, row.state, row.stage) == (
        "decision", "important", "open", "pr",
    )  # fmt: skip
    assert (row.path, row.line, row.quote) == ("store.py", 88, "    call()")
    assert (row.scenario, row.raised_sha, row.round) == ("stops at <path>/x", "h2", 1)
    assert row.detail == {
        "decision_id": str(setup.rule),
        "decision": f"- {setup.rule}: Retry 3 times (context: s)\n"
        f"  - supplemented by {extra}: Not for imports (context: s)",
        "seen": [str(setup.rule), str(extra)],
    }


async def test_a_finding_has_the_full_line_of_each_linked_decision(setup: Setup) -> None:
    extra = await make(setup.world, "Not for local reads", supplements=[setup.rule])
    part = await make(
        setup.world,
        "Wait 5 s",
        partially_supersedes=[DeclaredPartialReplacement(target=setup.rule, part="the backoff")],
    )
    await setup.apply(answer(setup.rule, difference(setup.rule)), setup.rule, extra, part)
    [row] = await setup.rows()
    assert row.detail["decision"] == (
        f"- {setup.rule}: Retry 3 times (context: s)\n"
        f"  - supplemented by {extra}: Not for local reads (context: s)\n"
        f"  - replaced in part by {part}: Wait 5 s (context: s); the part: the backoff"
    )


async def test_the_event_holds_the_results(setup: Setup) -> None:
    await setup.apply(answer(setup.rule))
    event = (await setup.world.meridian.dev_events(setup.run_id))[-1]
    assert (event.kind, event.actor, event.sha) == ("decision_check", "agent:opus", "h2")
    assert event.detail == {
        "full": True,
        "results": [
            {
                "decision_id": str(setup.rule), "result": "obeyed", "path": "store.py", "line": 88,
                "note": "at <path>/y",
            }
        ],
        "unanswered": {},
    }  # fmt: skip


async def test_a_refused_exception_that_still_holds_stays_one_refused_finding(
    setup: Setup,
) -> None:
    """Review Focus 1: the agent rewrote the line."""
    row = await setup.raised(refused=True)
    await setup.apply(answer(setup.rule, difference(setup.rule, row.id), earlier={row.id: "holds"}))
    assert await setup.rows() == [row]


@pytest.mark.parametrize("state", ["open", "disputed", "dispute_rejected"])
async def test_gone_closes_an_unsettled_finding(setup: Setup, state: FindingState) -> None:
    row = await setup.raised(state)
    await setup.apply(answer(setup.rule, earlier={row.id: "gone"}))
    [now] = await setup.rows()
    assert (now.state, now.closed_sha) == ("fixed", "h2")


async def test_not_checked_changes_nothing(setup: Setup) -> None:
    """Review Focus 2: a wrong quote twice."""
    row = await setup.raised()
    extra = await make(setup.world, "Not for imports", supplements=[setup.rule])
    result = DecisionResult(setup.rule, "not_checked", None, None, "the quote does not match")
    await setup.apply(CheckAnswer([result], [], {row.id: "not_checked"}), setup.rule, extra)
    assert await setup.rows() == [row]
    event = (await setup.world.meridian.dev_events(setup.run_id))[-1]
    assert event.detail["unanswered"] == {str(row.id): "the quote does not match"}


@pytest.mark.parametrize("state", ["dispute_accepted", "deferred", "overruled"])
@pytest.mark.parametrize("said", ["holds", "gone"])
async def test_a_settled_finding_never_changes(
    setup: Setup, state: FindingState, said: EarlierVerdict
) -> None:
    row = await setup.raised(state)
    extra = await make(setup.world, "Not for imports", supplements=[setup.rule])
    await setup.apply(answer(setup.rule, earlier={row.id: said}), setup.rule, extra)
    assert await setup.rows() == [row]


async def test_holds_takes_the_decision_in_force(setup: Setup) -> None:
    row = await setup.raised("disputed", refused=True)
    now = await change(setup.world, setup.rule)
    [given] = await setup.findings.earlier(setup.run_id, await setup.linked(now))
    assert (given.id, given.detail["decision_id"]) == (row.id, str(now))
    await setup.apply(answer(now, difference(now, row.id), earlier={row.id: "holds"}), now)
    [held] = await setup.rows()
    [decision] = await get(setup.world, now)
    assert (held.state, held.scenario) == ("disputed", row.scenario)
    assert held.detail == {
        "decision_id": str(now),
        "decision": decision_line(decision),
        "seen": [str(now)],
        "refused": True,
    }


async def test_earlier_gives_the_findings_that_the_check_must_judge(setup: Setup) -> None:
    other = await make(setup.world, "Other")
    kept = [
        (await setup.raised(state)).id
        for state in (
            "open", "disputed", "dispute_accepted", "dispute_rejected", "overruled",
        )
    ]  # fmt: skip
    # a deferred one is known by its open deferral, and by nothing after a person closed that
    for state in ("fixed", "dropped", "deferred"):
        await setup.raised(state)  # type: ignore[arg-type]
    await setup.apply(answer(other, difference(other)), other)
    await setup.world.meridian.add_findings(
        setup.run_id, [NewFinding("ci", "important", "red")], round=0, sha="h1", actor="meridian"
    )
    given = await setup.findings.earlier(setup.run_id, await setup.linked())
    assert [f.id for f in given] == kept


async def test_holds_takes_the_place_of_its_difference(setup: Setup) -> None:
    row = await setup.raised("disputed")
    moved = Difference(setup.rule, "remote.py", 12, "  send()", "sends once at /Users/me/z", row.id)
    await setup.apply(answer(setup.rule, moved, earlier={row.id: "holds"}))
    [now] = await setup.rows()
    assert (now.path, now.line, now.quote) == ("remote.py", 12, "  send()")
    assert (now.scenario, now.state) == ("sends once at <path>/z", "disputed")

    # with no difference that names it, the place stays
    await setup.apply(answer(setup.rule, earlier={row.id: "holds"}))
    assert await setup.rows() == [now]
