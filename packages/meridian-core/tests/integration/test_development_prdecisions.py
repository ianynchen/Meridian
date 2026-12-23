"""The decisions on an open PR (MERIDIAN-223): the full check with the PR review, the check of a
fix round, and the check after a decision changed; through the service, with the real store, the
real Binnacle, real git, a scripted agent and a fake GitHub."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest
from binnacle_core import NewDecision
from test_development_decisions import PLACE, World, difference, world  # noqa: F401
from test_development_service import (  # noqa: F401
    FIX_SCHEMA,
    IDS,
    Ask,
    Host,
    Turn,
    check_answer,
    commit,
    decisions_in,
    engine,
    fix_answer,
    found_in,
    gate_tools,
    git,
    good,
    green,
    host,
    make,
    part_of,
    ready,
    remotes,
    reviewed_prs,
    tools,
)
from test_integration_plan_checks import design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.application.assistants.engine import EngineTurn
from meridian.application.decisions.applies import Applies
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.development.ports import CAP, DevRunRow
from meridian.application.development.service import DevelopmentRefused, DevelopmentService
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

KEPT = {"decision": "keep", "reason": "only a person permits it"}
LEFT = "The change does not obey a decision. Close it first."


type Answering = Callable[[Ask], Awaitable[dict[str, object] | None]]


def holds(ask: Ask) -> dict[str, list[dict[str, object]]]:
    """The change still does not obey the one decision of the one earlier finding."""
    [row] = found_in(part_of(ask.prompt, "The earlier findings"))
    return {str(row["decision_id"]): [difference(ask, row["id"])]}


def unclear(verdict: bool = True, sessions: int | None = None) -> Answering:
    """Checks that leave the one earlier finding with no answer: each quotes a line that is not
    there, or (`verdict` False) says nothing of the finding. After `sessions` checks: clean ones."""
    answers: list[tuple[object, dict[str, object]]] = []

    async def turn(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "check":
            return None
        if "The earlier findings" not in ask.prompt:  # the retry gets the same answer
            return answers[-1][1] if answers[-1][0] is not None else None
        if sessions is not None and len(answers) >= sessions:
            answers.append((None, {}))
            return None
        [(i, [d])] = holds(ask).items()
        wrong = check_answer(ask, {i: [d | {"quote": "not in the file"}]})
        answers.append((i, wrong if verdict else check_answer(ask) | {"earlier": []}))
        return answers[-1][1]

    return turn


async def disputes(t: Turn) -> EngineTurn:
    return fix_answer(t, "disputed") if t.session.schema is FIX_SCHEMA else await good(t)


async def poll(
    world: World, host: Host, dev: DevelopmentService, head: str | None = None
) -> DevRunRow:
    """One poll with the PR of W1 open and mergeable at its head (or at `head`, a push from
    outside), and what it starts."""
    run = await world.run()
    assert run.pr_number is not None
    host.states[run.pr_number] = green(replace(run, head_sha=head or run.head_sha))
    await dev.poll_once()
    await dev.wait_idle()
    return await world.run()


async def rejected(world: World, host: Host, rule: UUID) -> DevelopmentService:
    """W1 at `pr_open`, judged, with one finding of `rule` that waits for the person."""
    world.script(lambda ask: {str(rule): [difference(ask)]}, answer=KEPT)
    world.engine.scripts[W1] = disputes
    dev = await world.drive()
    run = await poll(world, host, dev)
    assert (run.state, run.verdict) == ("pr_open", "has_issues")
    assert run.verdict_reasons == [
        {"kind": "decisions", "text": "The change does not obey 1 decision"}
    ]
    assert [f.state for f in await world.findings()] == ["dispute_rejected"]
    assert len(world.asks("check")) == 1  # the poll asks no check of a decision that did not change
    return dev


async def replace_it(world: World, rule: UUID, outcome: str = "Retry 2 times") -> UUID:
    made = await world.binnacle.record_long_term(
        NewDecision(
            domain="architecture", scenario="s", outcome=outcome, reasoning="r", source="t",
            supersedes=[rule],
        ),
        operator(),
    )  # fmt: skip
    return made.decision_id


async def supplement_it(world: World, rule: UUID) -> UUID:
    return await world.decide("Not for a test", supplements=[rule])


# -- the merge


async def test_a_finding_that_the_rounds_left_holds_the_merge(world: World, host: Host) -> None:
    """Review Focus 4, the merge part."""
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]}, *[holds] * CAP)
    dev = await world.drive()
    run = await poll(world, host, dev)
    assert (run.state, run.rounds_pre, run.rounds_post) == ("pr_open", CAP, 0)
    text = "The change does not obey 1 decision"
    assert host.named("set_status")[-1][2:4] == ("failure", text)
    assert f"- {text}\n" in host.named("add_comment")[-1][2]
    assert run.head_sha is not None
    with pytest.raises(DevelopmentRefused, match=f"^{LEFT}$"):
        await dev.merge(world.ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert host.named("merge_pull") == []
    view = await dev.work_order(world.ready.tdd, W1)
    assert view is not None and view.actions.retry is None


# -- with the PR review


@pytest.mark.unreviewed
async def test_the_pr_review_checks_another_head_with_the_lenses(world: World) -> None:
    await missed_at_the_review(world)
    run = await world.run()
    assert (run.state, run.pr_review_sha, run.decisions_sha) == (
        "pr_open", run.head_sha, run.head_sha,
    )  # fmt: skip
    checks = await world.events("decision_check")
    assert [e.detail["full"] for e in checks] == [True, False, True]
    assert checks[2].sha == run.head_sha != checks[0].sha
    fixed, found = await world.findings()
    assert (fixed.state, fixed.stage) == ("fixed", "pre_pr")
    assert (found.source, found.state, found.stage, found.path) == (
        "decision", "open", "pr", "README.md",
    )  # fmt: skip
    # the whole change; no lens and no verifier gets the decision or its finding
    assert "add a test" in part_of(world.asks("check")[2].prompt, "The review package")
    assert world.asks("lens") and world.asks("verify") == []
    assert all("Retry 3 times" not in a.prompt for a in world.asks("lens"))


@pytest.mark.unreviewed
async def test_the_pr_review_does_not_check_the_same_head_again(world: World) -> None:
    await world.decide("Retry 3 times")
    await world.drive()
    run = await world.run()
    assert run.pr_review_sha == run.decisions_sha == run.head_sha
    assert len(world.asks("check")) == 1


@pytest.mark.unreviewed
async def test_a_check_with_no_answer_stops_the_pr_review_as_a_lens_does(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]})
    scripted = world.engine.reviews[W1]

    async def third_fails(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind == "check" and len(world.asks("check")) > 2:
            return EngineTurn(False, None, "overloaded", {})
        return await scripted(ask)

    world.engine.reviews[W1] = third_fails
    await world.drive()
    run = await world.run()
    assert (run.state, run.pr_review_sha) == ("pr_open", None)
    assert run.decisions_sha != run.head_sha
    [failed] = await world.events("failed")
    assert (failed.sha, failed.detail) == (
        run.head_sha,
        {
            "pr_review": True,
            "decisions": True,
            "reason": "The decision check gave no answer: overloaded",
        },
    )
    assert world.asks("verify") == []


@pytest.mark.unreviewed
async def test_a_finding_of_a_failed_review_is_not_added_again(
    world: World, host: Host, remotes: Path, tmp_path: Path
) -> None:
    failing = True

    async def lens_fails(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind != "lens" or not failing:
            return await scripted(ask)
        async with asyncio.timeout(20):  # the check of the review stored its finding first
            while len(await world.events("decision_check")) < 3:
                await asyncio.sleep(0.01)
        return EngineTurn(False, None, "overloaded", {})

    dev = await missed_at_the_review(world, holds, start=False)
    scripted = world.engine.reviews[W1]
    world.engine.reviews[W1] = lens_fails
    await dev.start_wave(world.ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await world.run()
    assert (run.state, run.pr_review_sha) == ("pr_open", None)
    [failed] = await world.events("failed")
    assert "decisions" not in failed.detail  # the check ended before the lens failed
    before = await world.findings()
    assert [f.state for f in before] == ["fixed", "open"]

    failing = False
    tip = push_outside(remotes, tmp_path / "other", run.branch)
    run = await poll(world, host, dev, tip)
    assert run.pr_review_sha == run.decisions_sha == tip
    assert [(f.id, f.state) for f in await world.findings()] == [
        (f.id, f.state) for f in before
    ]  # fmt: skip


@pytest.mark.parametrize(("other_head", "full"), [(True, [True, True]), (False, [True, False])])
async def test_the_full_check_of_the_pr_review_answers_a_check_that_was_asked(
    world: World, host: Host, other_head: bool, full: list[bool]
) -> None:
    """When the review runs no check (the same head), the asked one still runs after it."""
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    run = await world.run()
    fields = {"decisions_sha": "another"} if other_head else {}
    assert await world.store.change_run(
        run.id, "pr_open", "pr_open", None, pr_review_sha=None, **fields
    )
    await world.store.ask_decision_check(run.id, {})
    world.script(holds, holds)  # the finding stays unsettled, so an asked check has work
    run = await poll(world, host, dev)
    assert (run.pr_review_sha, run.check_asked) == (run.head_sha, False)
    assert [e.detail["full"] for e in await world.events("decision_check")] == full


# -- a fix round


async def missed_at_the_review(
    world: World, *after: object, start: bool = True
) -> DevelopmentService:
    """W1 at `pr_open` with an open finding that the check of the PR review raised. `start`
    False: only the script and the service."""
    rule = await world.decide("Retry 3 times")
    miss = str(rule)
    world.script(
        lambda ask: {miss: [difference(ask)]},
        lambda ask: {},
        lambda ask: {miss: [difference(ask, path="README.md")]},
        *after,  # type: ignore[arg-type]
    )
    return await world.drive() if start else world.make(**world.parts)


@pytest.mark.unreviewed
async def test_a_round_closes_the_finding_after_its_push(world: World, host: Host) -> None:
    dev = await missed_at_the_review(world)
    before = await world.run()
    reviews = len(world.asks("re_review"))
    run = await poll(world, host, dev)
    assert run.rounds_post == 1 and run.head_sha != before.head_sha
    found = (await world.findings())[-1]
    assert (found.state, found.closed_sha) == ("fixed", run.head_sha)
    ask = world.asks("check")[-1]
    # the whole change of the run, not only the commits of the round
    assert "add a test" in part_of(ask.prompt, "The review package")
    assert str(found.id) in ask.prompt
    [re_review] = world.asks("re_review")[reviews:]
    assert found.scenario not in re_review.prompt  # its id is in the report of the coder
    assert (await poll(world, host, dev)).verdict == "passes"


@pytest.mark.unreviewed
async def test_a_round_that_still_does_not_obey_leaves_the_finding(
    world: World, host: Host
) -> None:
    dev = await missed_at_the_review(world, holds)
    run = await poll(world, host, dev)
    assert run.rounds_post == 1
    _, found = await world.findings()  # the same finding, not a third one
    assert found.state == "open"


@pytest.mark.unreviewed
async def test_a_round_that_is_not_pushed_closes_nothing(
    world: World, host: Host, remotes: Path, tmp_path: Path
) -> None:
    dev = await missed_at_the_review(world)
    before = await world.run()

    async def races(t: Turn) -> EngineTurn:
        push_outside(remotes, tmp_path / "other", before.branch)
        return await good(t)

    world.engine.scripts[W1] = races
    run = await poll(world, host, dev)
    assert (await world.events("push"))[-1].detail == {"rejected": True}
    assert (run.state, run.head_sha) == ("pr_open", before.head_sha)
    assert len(world.asks("check")) == 4  # the check of the round said that it is gone
    assert (await world.findings())[-1].state == "open"


@pytest.mark.unreviewed
async def test_a_round_whose_check_gives_no_answer_stores_no_finding(
    world: World, host: Host
) -> None:
    """Its commits are dropped, so a finding of its re-review names code that the PR does not
    have."""
    dev = await missed_at_the_review(world)
    before, run = await world.findings(), await world.run()

    async def turn(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind == "check":
            return EngineTurn(False, None, "overloaded", {})
        if ask.kind != "re_review":
            return None
        new = {
            "severity": "important", "path": "src/fix.py", "line": 1,
            "quote": ask.line("src/fix.py"), "scenario": "the fix breaks S1", "why": "wrong",
            "proof": None,
        }  # fmt: skip
        return {"verdicts": [], "new": [new]}

    world.engine.reviews[W1] = turn
    asked = len(world.asks("re_review"))
    after = await poll(world, host, dev)
    assert len(world.asks("re_review")) == asked + 1
    assert (await world.events("failed"))[-1].detail["reason"] == (
        "The reviewer gave no answer: overloaded"
    )
    assert after.head_sha == run.head_sha
    assert await world.findings() == before


@pytest.mark.unreviewed
async def test_a_finding_that_the_check_of_the_round_left_open_costs_no_round(
    world: World, host: Host
) -> None:
    """The agent fixed the code: what is missing is the answer of the check, so that runs again."""
    dev = await missed_at_the_review(world)
    asked = len(world.asks("check"))
    world.engine.reviews[W1] = unclear(sessions=1)
    run = await poll(world, host, dev)
    assert len(world.asks("check")) == asked + 3  # an answer, its retry, and the new check
    assert (run.rounds_post, run.check_asked) == (1, False)
    found = (await world.findings())[-1]
    assert (found.state, found.closed_sha) == ("fixed", run.head_sha)
    assert (await poll(world, host, dev)).verdict == "passes"


def push_outside(remotes: Path, folder: Path, branch: str) -> str:
    """A commit of the owner on the PR branch."""
    git(remotes, "clone", "-q", "-b", branch, str(remotes / "api.git"), str(folder))
    sha = commit(folder, "docs/owner.md", "the owner's change")
    git(folder, "push", "-q", "origin", branch)
    return sha


# -- a decision changes


@pytest.mark.parametrize("change", [replace_it, supplement_it])
async def test_a_changed_decision_that_the_code_obeys_closes_the_finding(
    world: World, host: Host, change: Callable[[World, UUID], Awaitable[UUID]]
) -> None:
    rule, other = await world.decide("Retry 3 times"), await world.decide("Use UTC")
    dev = await rejected(world, host, rule)
    before = await world.run()
    now = await change(world, rule)
    run = await poll(world, host, dev)
    assert (run.state, run.check_asked, run.verdict_sha) == ("pr_open", False, None)
    assert (run.head_sha, run.rounds_post) == (before.head_sha, 0)
    [f] = await world.findings()
    assert (f.state, f.closed_sha) == ("fixed", run.head_sha)
    [_, ask] = world.asks("check")
    assert str(now) in decisions_in(ask) and str(other) not in decisions_in(ask)
    assert "add a test" in part_of(ask.prompt, "The review package")
    [_, event] = await world.events("decision_check")
    assert (event.sha, event.detail["full"]) == (run.head_sha, False)
    assert (await poll(world, host, dev)).verdict == "passes"
    assert len(world.asks("check")) == 2


async def test_a_changed_decision_that_the_code_does_not_obey_keeps_the_state(
    world: World, host: Host
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    now = await replace_it(world, rule)
    world.script(holds)
    await poll(world, host, dev)
    [f] = await world.findings()
    assert (f.state, f.answer) == ("dispute_rejected", KEPT["reason"])
    assert (f.detail["decision_id"], f.detail["seen"]) == (str(now), [str(now)])
    assert "Retry 2 times" in str(f.detail["decision"])
    run = await poll(world, host, dev)
    assert [r["kind"] for r in run.verdict_reasons] == ["decisions"]
    assert len(world.asks("check")) == 2  # the state is seen: no more check


@pytest.mark.parametrize("act", ["discard", "rescope"])
async def test_a_decision_that_is_gone_closes_the_finding_with_no_session(
    world: World, host: Host, systems: SystemsService, act: str
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    asked = len(world.engine.asks)
    if act == "discard":
        await Discarder(world.binnacle).discard(rule, "Not a decision.", operator())
    else:
        other = await systems.create_system("Another", None)
        changer = ScopeChanger(world.binnacle, ScopeCatalog(systems))
        await changer.change(rule, Applies(systems=frozenset({other.id})), operator())
    run = await poll(world, host, dev)
    [f] = await world.findings()
    assert (f.state, f.closed_sha) == ("fixed", run.head_sha)
    assert run.verdict == "passes"  # of the same poll
    assert [a for a in world.engine.asks[asked:] if a.wo == W1] == []


async def test_a_decision_that_becomes_design_only_closes_its_finding(
    world: World, host: Host, systems: SystemsService
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    asked = len(world.engine.asks)
    design_only = Applies(everything=True, readers=frozenset({"design"}))
    await ScopeChanger(world.binnacle, ScopeCatalog(systems)).change(rule, design_only, operator())
    run = await poll(world, host, dev)
    [f] = await world.findings()
    assert (f.state, f.closed_sha) == ("fixed", run.head_sha)
    assert run.verdict == "passes"
    assert [a for a in world.engine.asks[asked:] if a.wo == W1] == []


async def test_a_failed_check_starts_again_only_for_another_change(
    world: World, host: Host
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    now = await replace_it(world, rule)

    async def silent(ask: Ask) -> dict[str, object] | EngineTurn | None:
        return EngineTurn(False, None, "overloaded", {}) if ask.kind == "check" else None

    world.engine.reviews[W1] = silent
    run = await poll(world, host, dev)
    assert (run.state, run.check_asked) == ("pr_open", False)
    [failed] = await world.events("failed")
    assert (failed.sha, failed.detail) == (
        run.head_sha,
        {"decisions": True, "reason": "The decision check gave no answer: overloaded"},
    )
    [f] = await world.findings()
    assert (f.state, f.detail["tried"]) == ("dispute_rejected", [str(now)])
    asked = len(world.asks("check"))
    run = await poll(world, host, dev)
    assert (run.verdict, len(world.asks("check"))) == ("has_issues", asked)

    world.script()
    await replace_it(world, now, "Retry 1 time")
    await poll(world, host, dev)
    assert len(world.asks("check")) == asked + 1
    assert [f.state for f in await world.findings()] == ["fixed"]


async def test_a_second_change_during_the_check_is_found_by_the_next_poll(
    world: World, host: Host
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    first = await replace_it(world, rule)
    second: list[UUID] = []

    async def changes(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "check" and not second:
            second.append(await replace_it(world, first, "Retry 1 time"))
        return None  # it obeys

    world.engine.reviews[W1] = changes
    await poll(world, host, dev)
    assert decisions_in(world.asks("check")[-1]) == [str(first)]
    # the answer was for a decision that is out of force now
    assert [f.state for f in await world.findings()] == ["dispute_rejected"]
    await poll(world, host, dev)
    assert decisions_in(world.asks("check")[-1]) == [str(second[0])]
    assert [f.state for f in await world.findings()] == ["fixed"]


async def test_a_change_during_a_fix_round_is_checked_after_it(world: World, host: Host) -> None:
    """Review Focus 5."""
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    in_round, go = asyncio.Event(), asyncio.Event()

    async def waits(t: Turn) -> EngineTurn:
        in_round.set()
        await go.wait()
        return await good(t)

    world.engine.scripts[W1] = waits
    await dev.add_note(world.ready.tdd, W1, "Use a set.", operator())
    async with asyncio.timeout(30):
        await in_round.wait()
    await replace_it(world, rule)
    await dev.poll_once()
    run = await world.run()
    assert (run.state, run.check_asked) == ("fixing", False)
    assert "tried" not in (await world.findings())[0].detail
    go.set()
    await dev.wait_idle()
    assert ((await world.run()).rounds_post, len(world.asks("check"))) == (1, 1)

    run = await poll(world, host, dev)
    assert len(world.asks("check")) == 2
    assert [f.state for f in await world.findings()] == ["fixed", "fixed"]
    assert run.state == "pr_open"


async def test_an_owner_push_before_the_check_does_not_lose_it(
    world: World, host: Host, remotes: Path, tmp_path: Path
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    await replace_it(world, rule)
    tip = push_outside(remotes, tmp_path / "other", (await world.run()).branch)
    run = await poll(world, host, dev)  # GitHub still gives the old head
    assert (run.state, run.head_sha, run.check_asked) == ("pr_open", tip, False)
    assert len(world.asks("check")) == 2
    [f] = await world.findings()
    assert (f.state, f.closed_sha) == ("fixed", tip)


async def test_with_no_binnacle_the_poll_changes_no_finding(world: World, host: Host) -> None:
    rule = await world.decide("Retry 3 times")
    await (await rejected(world, host, rule)).aclose()
    await Discarder(world.binnacle).discard(rule, "Not a decision.", operator())
    before = await world.findings()
    dev = world.make()
    run = await poll(world, host, dev)
    assert await world.findings() == before
    assert (run.verdict, run.check_asked) == ("has_issues", False)
