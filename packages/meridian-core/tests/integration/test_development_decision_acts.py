"""What the person does with a decision finding on an open PR (MERIDIAN-223): send back, defer,
check again; the section "Decisions" of the work order page, and `look_soon`. Through the service,
with the real store, the real Binnacle, real git, a scripted agent and a fake GitHub."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from test_development_decisions import PLACE, World, difference, world  # noqa: F401
from test_development_prdecisions import (
    KEPT,
    disputes,
    holds,
    missed_at_the_review,
    poll,
    rejected,
    replace_it,
    unclear,
)
from test_development_service import (  # noqa: F401
    Ask,
    Host,
    Turn,
    ci_at,
    decisions_in,
    engine,
    fix_answer,
    found_in,
    gate_tools,
    good,
    green,
    host,
    make,
    part_of,
    ready,
    remotes,
    reviewed_prs,
    tools,
    with_ci,
)
from test_integration_plan_checks import design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.application.assistants.engine import EngineTurn
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.development.actions import Button
from meridian.application.development.decisionview import DecisionsView
from meridian.application.development.ports import CAP, DevRunRow, NewFinding, NewRun
from meridian.application.development.service import (
    DevelopmentRefused,
    DevelopmentService,
    WorkOrderView,
)
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

ME = operator().as_str()
ON = Button(True, None)
REASON = "A retry at the start hides a wrong DSN."
CLOSED = "This finding does not wait now. Read the page again."
WORKS = "The agent works on the findings first."


async def silent(ask: Ask) -> dict[str, object] | EngineTurn | None:
    return EngineTurn(False, None, "overloaded", {}) if ask.kind == "check" else None


async def page(world: World, dev: DevelopmentService) -> WorkOrderView:
    view = await dev.work_order(world.ready.tdd, W1)
    assert view is not None
    return view


async def section(world: World, dev: DevelopmentService) -> DecisionsView:
    found = (await page(world, dev)).decisions
    assert found is not None
    return found


async def only(world: World) -> UUID:
    [f] = await world.findings()
    return f.id


# -- send back


async def send_back(world: World, dev: DevelopmentService) -> DevRunRow:
    await dev.send_back(world.ready.tdd, W1, await only(world), operator())
    await dev.wait_idle()
    return await world.run()


async def test_a_sent_back_finding_gets_one_round_past_the_cap(world: World, host: Host) -> None:
    """The agent disputes it again: that is refused, and it fixes the code."""
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    before = await world.run()
    assert await world.store.change_run(before.id, "pr_open", "pr_open", None, rounds_post=CAP)

    async def stubborn(t: Turn) -> EngineTurn:
        first = replace(t, prompt=t.session.prompts[0])  # the ids of the round
        return fix_answer(first, "disputed" if t.n == 1 else "fixed")

    world.engine.scripts[W1] = stubborn
    run = await send_back(world, dev)
    assert (run.state, run.rounds_post, run.asked) == ("pr_open", CAP + 1, False)
    [f] = await world.findings()
    assert (f.state, f.stage, f.detail["refused"]) == ("fixed", "pr", True)
    fixing = world.engine.of(W1)[-1]
    [given] = found_in(fixing.prompts[0])
    assert given["refused"] is True
    assert "the owner refused the exception" in fixing.prompts[1]
    [asked] = await world.events("again")
    assert (asked.actor, asked.sha, asked.detail) == (ME, before.head_sha, {"finding": str(f.id)})
    assert (await poll(world, host, dev)).verdict == "passes"


async def test_a_round_that_does_not_fix_it_waits_for_the_person_again(
    world: World, host: Host
) -> None:
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    run = await world.run()
    assert await world.store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=CAP)
    world.engine.scripts[W1] = good
    world.script(holds)
    await send_back(world, dev)
    run = await poll(world, host, dev)  # no second round
    assert (run.rounds_post, run.verdict) == (CAP + 1, "has_issues")
    shown = await section(world, dev)
    assert ([f.waits for f in shown.findings], shown.acts) == ([True], ON)
    assert [f.detail["refused"] for f in await world.findings()] == [True]


# -- defer


async def defer(world: World, dev: DevelopmentService) -> DevRunRow:
    await dev.defer(world.ready.tdd, W1, await only(world), f" {REASON} ", operator())
    await dev.wait_idle()
    return await world.run()


async def test_a_deferred_finding_does_not_hold_the_merge(world: World, host: Host) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    run = await defer(world, dev)
    assert run.verdict == "passes"
    [f] = await world.findings()
    assert f.state == "deferred"
    [row] = await world.store.open_deferrals(run.repo_id)
    assert (row.decision_id, row.finding_id, row.run_id, row.work_order) == (rule, f.id, run.id, W1)
    assert (row.path, row.line, row.quote, row.difference) == (PLACE, 1, f.quote, f.scenario)
    assert (row.reason, row.deferred_by) == (REASON, ME)
    scopes = world.parts["decisions"]._scopes  # type: ignore[attr-defined]
    assert isinstance(scopes, DocumentScopes)
    scope = await scopes.of_component(run.tdd_id, run.component)
    assert row.module_id == (scope.modules[0].id if scope and scope.modules else None)
    [event] = await world.events("defer")
    assert (event.actor, event.sha) == (ME, run.head_sha)
    assert event.detail == {"finding": str(f.id), "reason": REASON}

    view = await page(world, dev)
    assert view.actions.merge == ON and view.decisions is not None
    assert view.decisions.findings == ()
    assert [r.result for r in view.decisions.results] == ["deferred"]
    assert run.head_sha is not None
    await dev.merge(world.ready.tdd, W1, sha=run.head_sha, overrule=False, actor=operator())
    assert (await world.run()).state == "merged"


@pytest.mark.parametrize("second_place", [False, True])
async def test_a_later_run_of_the_repo_knows_the_deferral(
    world: World, host: Host, second_place: bool
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    old = await defer(world, dev)
    assert old.head_sha is not None
    await dev.merge(world.ready.tdd, W1, sha=old.head_sha, overrule=False, actor=operator())
    await dev.wait_idle()

    def again(ask: Ask) -> dict[str, list[dict[str, object]]]:
        [given] = found_in(part_of(ask.prompt, "The open deferrals"))
        found = [difference(ask, given["id"])]
        return {str(rule): [*found, difference(ask, path="README.md")] if second_place else found}

    world.script(again, answer=KEPT)
    [new] = await world.store.start_development(
        old.tdd_id, 1,
        [NewRun(old.plan_id, old.plan_revision_id, old.component, W1, old.title, old.repo_id,
                "meridian/later", old.base_ref, old.tier_start)],
    )  # fmt: skip
    assert new.id != old.id
    await dev.resume(old.tdd_id, operator())
    await dev.wait_idle()
    run = await world.store.dev_run(new.id)
    assert run is not None and (run.state, run.error) == ("pr_open", None)
    found = [(f.path, f.state) for f in await world.store.findings(new.id)]
    assert found == ([("README.md", "dispute_rejected")] if second_place else [])
    shown = await section(world, dev)
    assert [r.result for r in shown.results] == ["not_obeyed" if second_place else "deferred"]


async def test_a_closed_deferral_is_reported_by_the_next_check_of_the_run(
    world: World, host: Host
) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(
        lambda ask: {str(rule): [difference(ask), difference(ask, path="README.md")]}, answer=KEPT
    )
    world.engine.scripts[W1] = disputes
    dev = await world.drive()
    run = await poll(world, host, dev)
    first = next(f for f in await world.findings() if f.path == PLACE)
    await dev.defer(world.ready.tdd, W1, first.id, REASON, operator())
    await dev.wait_idle()

    def both(ask: Ask) -> dict[str, list[dict[str, object]]]:
        """Each difference names the finding or the deferral of its place that the check got."""
        known = [
            row
            for part in ("The earlier findings", "The open deferrals")
            if "{" in (text := part_of(ask.prompt, part))
            for row in found_in(text)
        ]
        ids = {str(row["path"]): str(row["id"]) for row in known}
        return {
            decisions_in(ask)[0]: [
                difference(ask, ids.get(path), path=path) for path in (PLACE, "README.md")
            ]
        }

    now = await replace_it(world, rule)
    world.script(both)
    await poll(world, host, dev)
    assert len(await world.findings()) == 2  # the deferral is open: known

    [deferral] = await world.store.open_deferrals(run.repo_id)
    await world.store.close_deferral(deferral.id)
    await replace_it(world, now, "Retry 1 time")
    world.script(both)
    await poll(world, host, dev)
    assert [(f.path, f.state) for f in await world.findings()][2:] == [(PLACE, "open")]


# -- check again


async def test_a_check_with_no_answer_for_the_changed_decision_can_run_again(
    world: World, host: Host
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    now = await replace_it(world, rule)

    world.engine.reviews[W1] = unclear()
    await poll(world, host, dev)
    assert (await world.run()).verdict_sha is None  # the next poll judges the head again
    asked = len(world.asks("check"))
    await poll(world, host, dev)
    await poll(world, host, dev)
    assert len(world.asks("check")) == asked  # the poll does not start it again
    shown = await section(world, dev)
    assert shown.failed is not None
    assert shown.failed.startswith("The decision check gave no answer: ")
    assert "the quote does not match" in shown.failed
    assert [r.result for r in shown.results] == ["not_checked"]
    assert [f.state for f in await world.findings()] == ["dispute_rejected"]

    world.script(holds)
    await dev.check_again(world.ready.tdd, W1, operator())
    await dev.wait_idle()
    assert (await section(world, dev)).failed is None
    [f] = await world.findings()
    assert (f.state, f.detail["seen"]) == ("dispute_rejected", [str(now)])


async def test_a_check_that_failed_after_a_change_runs_again(world: World, host: Host) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    await replace_it(world, rule)
    world.engine.reviews[W1] = silent
    await poll(world, host, dev)
    await poll(world, host, dev)
    shown = await section(world, dev)
    assert shown.failed == "The decision check gave no answer: overloaded"
    assert shown.acts == shown.check_again == ON
    asked = len(world.asks("check"))

    world.script()  # the change obeys the new decision
    await dev.check_again(world.ready.tdd, W1, operator())
    await dev.wait_idle()
    assert len(world.asks("check")) == asked + 1
    assert [f.state for f in await world.findings()] == ["fixed"]
    [event] = await world.events("again")
    assert (event.actor, event.sha) == (ME, (await world.run()).head_sha)
    assert (await section(world, dev)).failed is None
    with pytest.raises(DevelopmentRefused, match=r"^No check failed on this head\.$"):
        await dev.check_again(world.ready.tdd, W1, operator())


@pytest.mark.unreviewed
async def test_a_full_check_that_failed_in_the_pr_review_runs_again(
    world: World, host: Host
) -> None:
    """The head has no finding of a decision yet: the new check reads all decisions."""
    dev = await missed_at_the_review(world, start=False)
    scripted = world.engine.reviews[W1]

    async def third_fails(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind == "check" and len(world.asks("check")) > 2:
            return EngineTurn(False, None, "overloaded", {})
        return await scripted(ask)

    world.engine.reviews[W1] = third_fails
    await dev.start_wave(world.ready.tdd, 1, operator())
    await dev.wait_idle()
    assert [f.state for f in await world.findings()] == ["fixed"]

    for turn in (third_fails, scripted):  # the first new check fails too, as a step of its own
        assert (await section(world, dev)).failed == "The decision check gave no answer: overloaded"
        asked = len(world.asks("check"))
        world.engine.reviews[W1] = turn
        await dev.check_again(world.ready.tdd, W1, operator())
        await dev.wait_idle()
        assert len(world.asks("check")) > asked
    run = await world.run()
    assert (run.state, run.decisions_sha) == ("pr_open", run.head_sha)
    last = (await world.events("decision_check"))[-1]
    assert (last.detail["full"], last.sha) == (True, run.head_sha)
    _, new = await world.findings()
    assert (new.state, new.stage, new.path) == ("open", "pr", "README.md")
    assert (await section(world, dev)).failed is None


@pytest.mark.parametrize("verdict", [True, False])
async def test_a_full_check_of_the_pr_review_that_left_a_finding_runs_again(
    world: World, host: Host, verdict: bool
) -> None:
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    run = await world.run()
    assert await world.store.change_run(
        run.id, "pr_open", "pr_open", None, pr_review_sha=None, decisions_sha="another"
    )
    world.engine.reviews[W1] = unclear(verdict)
    run = await poll(world, host, dev)
    assert run.pr_review_sha == run.decisions_sha == run.head_sha
    shown = await section(world, dev)
    why = "the quote does not match" if verdict else "no verdict on an earlier finding"
    assert shown.failed is not None and why in shown.failed
    assert shown.failed.startswith("The decision check gave no answer: ")
    assert shown.check_again == ON

    world.script()  # the change obeys
    await dev.check_again(world.ready.tdd, W1, operator())
    await dev.wait_idle()
    assert [f.state for f in await world.findings()] == ["fixed"]
    assert (await section(world, dev)).failed is None


async def test_a_sent_back_finding_with_no_answer_can_be_checked_again(
    world: World, host: Host
) -> None:
    """The agent fixed the code in the last round, and no check says so."""
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    before = await world.run()
    assert await world.store.change_run(before.id, "pr_open", "pr_open", None, rounds_post=CAP)
    world.engine.scripts[W1] = good
    world.engine.reviews[W1] = unclear()
    asked = len(world.asks("check"))
    await send_back(world, dev)
    run = await poll(world, host, dev)
    assert run.head_sha != before.head_sha and run.verdict == "has_issues"
    assert len(world.asks("check")) == asked + 4  # that of the round and one more, with retries
    assert (await section(world, dev)).check_again == ON

    world.script()
    await dev.check_again(world.ready.tdd, W1, operator())
    await dev.wait_idle()
    assert [f.state for f in await world.findings()] == ["fixed"]
    run = await poll(world, host, dev)
    assert (run.verdict, run.rounds_post) == ("passes", CAP + 1)


@pytest.mark.unreviewed
async def test_a_full_check_that_a_failed_lens_stopped_runs_again(world: World, host: Host) -> None:
    dev = await missed_at_the_review(world, start=False)
    scripted, in_check = world.engine.reviews[W1], asyncio.Event()

    async def lens_fails(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind == "lens":
            async with asyncio.timeout(20):
                await in_check.wait()
            return EngineTurn(False, None, "overloaded", {})
        if ask.kind == "check" and len(world.asks("check")) > 2:
            in_check.set()
            await asyncio.Event().wait()  # until the failure of the lens cancels it
        return await scripted(ask)

    world.engine.reviews[W1] = lens_fails
    await dev.start_wave(world.ready.tdd, 1, operator())
    await dev.wait_idle()
    [failed] = await world.events("failed")
    assert (failed.detail["pr_review"], failed.detail["decisions"]) == (True, True)
    assert "lens gave no answer: overloaded" in str(failed.detail["reason"])
    shown = await section(world, dev)
    assert (shown.failed, shown.check_again) == (failed.detail["reason"], ON)

    world.engine.reviews[W1] = scripted
    await dev.check_again(world.ready.tdd, W1, operator())
    await dev.wait_idle()
    run = await world.run()
    assert run.decisions_sha == run.head_sha
    assert (await world.findings())[-1].path == "README.md"
    assert (await section(world, dev)).failed is None


# -- the refusals


type Act = Callable[[World, DevelopmentService, UUID], Awaitable[None]]


async def sends(world: World, dev: DevelopmentService, finding: UUID) -> None:
    await dev.send_back(world.ready.tdd, W1, finding, operator())


async def defers(world: World, dev: DevelopmentService, finding: UUID) -> None:
    await dev.defer(world.ready.tdd, W1, finding, REASON, operator())


async def checks(world: World, dev: DevelopmentService, finding: UUID) -> None:
    await dev.check_again(world.ready.tdd, W1, operator())


async def refused(act: Act, world: World, dev: DevelopmentService, finding: UUID, why: str) -> None:
    """The act is refused with `why` and changes nothing."""
    run, before = await world.run(), await world.findings()
    events = await world.store.dev_events(run.id)
    with pytest.raises(DevelopmentRefused) as error:
        await act(world, dev, finding)
    assert str(error.value) == why
    assert (await world.run(), await world.findings()) == (run, before)
    assert await world.store.dev_events(run.id) == events
    assert await world.store.open_deferrals(run.repo_id) == []


@pytest.mark.parametrize("act", [sends, defers])
async def test_an_act_needs_an_unsettled_decision_finding(
    world: World, host: Host, act: Act
) -> None:
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    run, mine = await world.run(), await only(world)
    [nit] = await world.store.add_findings(
        run.id, [NewFinding("reviewer", "nit", "a name")], round=0, sha=run.head_sha,
        actor="agent:opus", stage="pr",
    )  # fmt: skip
    for other in (uuid4(), nit.id):
        await refused(act, world, dev, other, CLOSED)
    await world.store.set_finding(mine, "fixed")
    await refused(act, world, dev, mine, CLOSED)


@pytest.mark.parametrize("act", [sends, defers, checks])
async def test_an_act_waits_for_the_round_or_the_check_that_is_due(
    world: World, host: Host, act: Act
) -> None:
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    run, mine = await world.run(), await only(world)

    async def write(**fields: object) -> None:
        assert await world.store.change_run(run.id, "pr_open", "pr_open", None, **fields)

    await write(check_asked=True)
    await refused(act, world, dev, mine, "Meridian checks the decisions first.")
    await write(check_asked=False, asked=True)
    await refused(act, world, dev, mine, WORKS)
    assert (await section(world, dev)).acts == Button(False, WORKS)
    await write(asked=False)
    [other] = await world.store.add_findings(
        run.id, [NewFinding("reviewer", "important", "S1 fails")], round=0, sha=run.head_sha,
        actor="agent:opus", stage="pr",
    )  # fmt: skip
    await refused(act, world, dev, mine, WORKS)
    await world.store.set_finding(other.id, "fixed")
    assert await world.store.change_run(run.id, "pr_open", "fixing", None)
    await refused(act, world, dev, mine, "The agent works on this PR now.")
    assert await world.store.change_run(run.id, "fixing", "merged", None)
    await refused(act, world, dev, mine, "The run is merged")


@pytest.mark.unreviewed
async def test_the_agent_acts_first_while_ci_runs_after_its_round(
    world: World, host: Host, systems: SystemsService
) -> None:
    dev = await missed_at_the_review(world, holds)
    await with_ci(systems)
    ci_at(host, await world.run(), "success")
    await dev.poll_once()
    await dev.wait_idle()
    run = await world.run()
    host.states[run.pr_number or 0] = green(run)  # the new head: CI has no result yet
    await dev.poll_once()
    await dev.wait_idle()
    run = await world.run()
    assert (run.state, run.verdict, run.rounds_post) == ("pr_open", "checking", 1)
    open_one = (await world.findings())[-1]
    assert (open_one.source, open_one.state) == ("decision", "open")
    for act in (sends, defers):
        await refused(act, world, dev, open_one.id, WORKS)
    shown = await section(world, dev)
    assert (shown.acts, [f.waits for f in shown.findings]) == (Button(False, WORKS), [False])


async def test_a_deferral_needs_a_reason_and_an_act_needs_a_run(world: World, host: Host) -> None:
    dev = await rejected(world, host, await world.decide("Retry 3 times"))
    mine = await only(world)
    for text, why in (("  \n", "Write a text first"), ("x" * 1001, "more than 1000 characters")):
        with pytest.raises(ValueError, match=why):
            await dev.defer(world.ready.tdd, W1, mine, text, operator())
    assert [f.state for f in await world.findings()] == ["dispute_rejected"]
    with pytest.raises(LookupError):
        await dev.send_back(world.ready.tdd, "WO-NONE-01", mine, operator())


# -- the page


async def test_the_page_shows_the_decisions_apart_from_the_findings(
    world: World, host: Host
) -> None:
    rule = await world.decide("Retry 3 times")
    await world.decide("Use UTC")
    dev = await rejected(world, host, rule)
    view = await page(world, dev)
    assert view.findings == () and view.decisions is not None
    shown = view.decisions
    assert (shown.checked, shown.others, shown.failed, shown.acts) == (2, 1, None, ON)
    assert [(r.decision_id, r.outcome, r.applies, r.result) for r in shown.results] == [
        (rule, "Retry 3 times", (), "not_obeyed")
    ]
    [f] = shown.findings
    assert (f.outcome, f.answer, f.waits) == ("Retry 3 times", KEPT["reason"], True)

    now = await replace_it(world, rule)
    world.script(holds)
    await poll(world, host, dev)
    shown = await section(world, dev)
    assert (shown.checked, shown.others) == (2, 1)  # the old one is not counted beside the new one
    assert [(r.decision_id, r.outcome) for r in shown.results] == [(now, "Retry 2 times")]
    assert [f.decision_id for f in shown.findings] == [now]


async def test_with_no_decision_the_page_says_that_none_applies(world: World) -> None:
    shown = await section(world, await world.drive())
    assert (shown.checked, shown.others, shown.results, shown.findings) == (0, 0, (), ())
    assert shown.failed is None


async def test_with_no_binnacle_the_page_has_no_section(world: World) -> None:
    world.parts.clear()
    dev = await world.drive()
    assert (await page(world, dev)).decisions is None


# -- look soon


async def test_look_soon_polls_once_and_never_two_at_once(
    world: World, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    rule = await world.decide("Retry 3 times")
    dev = await rejected(world, host, rule)
    started, go = asyncio.Event(), asyncio.Event()
    real, active, seen = dev.poll_once, 0, list[int]()

    async def held() -> None:
        nonlocal active
        active += 1
        seen.append(active)
        started.set()
        await go.wait()
        await real()
        active -= 1

    monkeypatch.setattr(dev, "poll_once", held)
    await dev.start()  # its own poll comes after 60 s
    dev.look_soon()
    async with asyncio.timeout(20):
        await started.wait()
    # the poll that runs may have read the decision before this change: one more poll follows
    await Discarder(world.binnacle).discard(rule, "Not a decision.", operator())
    dev.look_soon()
    dev.look_soon()
    go.set()
    async with asyncio.timeout(20):
        while len(seen) < 2 or active:
            await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    assert seen == [1, 1]
    assert [f.state for f in await world.findings()] == ["fixed"]
