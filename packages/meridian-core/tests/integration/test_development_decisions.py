"""The check of a change against the promoted decisions before the PR (MERIDIAN-223): through the
review loop, with the real store, the real Binnacle, real git and a scripted agent."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID

import pytest
from binnacle_core import Binnacle, NewDecision, Ref
from test_development_service import (  # noqa: F401
    FIX_SCHEMA,
    IDS,
    SCHEMA,
    Ask,
    FakeEngine,
    Host,
    Make,
    Turn,
    answer,
    check_answer,
    clean_review,
    commit,
    decisions_in,
    engine,
    fix_answer,
    folder_of,
    found_in,
    gate_tools,
    good,
    host,
    make,
    part_of,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    tools,
)
from test_development_store import make_tdd, new_run
from test_draft_runner import FakeEngine as DocumentEngine
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_revise_runner import turn as document_turn
from test_store_deferrals import DEFER, deferral
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.development.ports import (
    CAP,
    DevEventRow,
    DevRunRow,
    FindingRow,
    NewFinding,
)
from meridian.application.development.service import DevelopmentService
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.sweep import DecisionSweep
from meridian.application.systems.service import SystemsService

PLACE = "tests/test_it.py"  # the file that the scripted coder commits


def difference(ask: Ask, same_as: str | None = None, path: str = PLACE) -> dict[str, object]:
    return {
        "path": path, "line": 1, "quote": ask.line(path), "text": f"no retry in {path}",
        "same_as": same_as,
    }  # fmt: skip


#: What a check answers: the differences by decision id.
type Checking = Callable[[Ask], dict[str, list[dict[str, object]]]]


@dataclass
class World:
    make: Make
    ready: Integration
    engine: FakeEngine
    store: MeridianStore
    binnacle: Binnacle
    parts: dict[str, object]

    async def decide(
        self, outcome: str, supplements: Sequence[UUID] = (), work: str | None = None
    ) -> UUID:
        """A promoted decision with no scope: each work order reads it, but not one with the
        `work` design."""
        made = await self.binnacle.record_long_term(
            NewDecision(
                domain="architecture", scenario="s", outcome=outcome, reasoning="r", source="t",
                supplements=list(supplements),
                refs=[] if work is None else [Ref(role="subject", kind="work", identifier=work)],
            ),
            operator(),
        )  # fmt: skip
        return made.decision_id

    def script(self, *checks: Checking, **answers: dict[str, object] | None) -> None:
        """The checks of W1 in their order, then clean ones; `answers`: the other reviewer turns
        by kind."""
        left = list(checks)

        async def turn(ask: Ask) -> dict[str, object] | None:
            if ask.kind == "check" and left:
                return check_answer(ask, left.pop(0)(ask))
            return answers.get(ask.kind)

        self.engine.reviews[W1] = turn

    async def drive(self) -> DevelopmentService:
        return await run_wave(self.make, self.ready, **self.parts)

    async def run(self) -> DevRunRow:
        return await run_of(self.store, self.ready.tdd, W1)

    async def findings(self) -> list[FindingRow]:
        return await self.store.findings((await self.run()).id)

    async def events(self, kind: str) -> list[DevEventRow]:
        return [e for e in await self.store.dev_events((await self.run()).id) if e.kind == kind]

    def asks(self, kind: str) -> list[Ask]:
        return [a for a in self.engine.asks if (a.wo, a.kind) == (W1, kind)]


@pytest.fixture
async def world(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    store: Binnacle, systems: SystemsService,
) -> World:  # fmt: skip
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    reads = DocumentReads(meridian_store)
    decisions = RunDecisions(
        reads, DocumentScopes(reads, systems), AwaitingDesign(reads, store, meridian_store), systems,
        DecisionSweep(store, DomainsService(meridian_store, store), meridian_store),
    )  # fmt: skip
    links = DecisionLinks(store)
    parts: dict[str, object] = {
        "decisions": decisions, "links": links, "deferrals": Deferrals(meridian_store, links),
        "promoted": PromotedDecisions(store, ScopeCatalog(systems)),
    }  # fmt: skip
    return World(make, ready, engine, meridian_store, store, parts)


async def no_fix(t: Turn) -> EngineTurn:
    """A fix round with no answer: it fails the run."""
    if t.session.schema is FIX_SCHEMA:
        return EngineTurn(
            True, {"answers": [], "tests": [], "proof": [], "changed_tests": []}, None, {}
        )
    return await good(t)


async def test_a_miss_that_the_agent_fixes(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]})
    await world.drive()
    run = await world.run()
    assert (run.state, run.error, run.rounds_pre) == ("pr_open", None, 1)
    [f] = await world.findings()
    assert (f.source, f.severity, f.stage, f.state) == ("decision", "important", "pre_pr", "fixed")
    assert (f.path, f.closed_sha) == (PLACE, run.head_sha)
    # the full check, at the head of the first review; then the one of the finding's decision
    checks = await world.events("decision_check")
    assert [(e.detail["full"], e.sha) for e in checks] == [
        (True, run.decisions_sha), (False, run.head_sha),
    ]  # fmt: skip
    assert run.decisions_sha != run.head_sha
    # both checks read the whole change, with the reviewer's profile and the brief
    assert run.base_sha is not None
    for ask in world.asks("check"):
        assert "add a test" in part_of(ask.prompt, "The review package")
        assert ask.profile == "opus" and f"# {W1}: " in ask.prompt
        assert "Decisions in force" not in ask.prompt
    # the fixer gets the text of the decision; the other reviews do not
    fixing = world.engine.of(W1)[1].prompts[0]
    [given] = found_in(fixing)
    assert given["decision"] == f"- {rule}: Retry 3 times (context: s)"
    others = [*world.asks("review"), *world.asks("re_review")]
    assert len(others) == 2 and all("Retry 3 times" not in a.prompt for a in others)


async def test_a_difference_gets_the_line_of_its_quote(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask) | {"line": 9}]})
    world.engine.scripts[W1] = no_fix
    await world.drive()
    [f] = await world.findings()
    assert (f.path, f.line, f.state) == (PLACE, 1, "open")
    assert len(world.asks("check")) == 1
    [check] = await world.events("decision_check")
    [result] = check.detail["results"]  # type: ignore[attr-defined]
    assert (result["result"], result["line"]) == ("not_obeyed", 1)


async def test_the_brief_and_the_check_read_the_decisions_for_code(
    world: World, tmp_path: Path
) -> None:
    design = await world.decide("Keep one port", work="design")
    code = await world.decide("Test first", work="code")
    both = await world.decide("Use UTC")
    await world.drive()
    brief = (folder_of(tmp_path, await world.run()) / "brief.md").read_text()
    assert f"- {code}: Test first" in brief and f"- {both}: Use UTC" in brief
    assert str(design) not in brief and "Keep one port" not in brief
    [check] = world.asks("check")
    assert set(decisions_in(check)) == {str(code), str(both)}


async def test_a_design_gap_gives_the_text_of_a_code_only_rule_to_the_low_level_tdd(
    world: World, service: AuthoringService
) -> None:
    """The run that corrects the low-level TDD does not have the rule in its list."""
    code = await world.decide("Retry three times", work="code")
    both = await world.decide("Use UTC")
    question = f"Follow {code} (Retry three times) or the work order, which permits no retry?"
    gap = {"missing": f"{code}: the work order permits no retry.", "touches": "The call.",
           "question": question}  # fmt: skip

    async def stops(t: Turn) -> EngineTurn:
        commit(t.cwd, "src/part.py", "part one")
        return answer([], status="design_gap", gap=gap)

    world.engine.scripts[W1] = stops
    await world.drive()
    run = await world.run()
    assert run.state == "stopped" and run.gap_thread_id is not None
    await service.reply(run.gap_thread_id, "Follow the decision.", operator())
    fake = DocumentEngine([document_turn({"suggestions": [], "review_items": []})])
    decisions = world.parts["decisions"]
    assert isinstance(decisions, RunDecisions)
    runner = DraftRunner(service, load_declaration(), fake, decisions=decisions)
    await runner.start_answer(run.gap_thread_id)
    await runner.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    rule, kept = [decision_line((await world.binnacle.get_many([i]))[0]) for i in (code, both)]
    assert question in prompt
    assert rule not in prompt and kept in prompt


async def test_the_full_check_goes_with_the_first_review(world: World) -> None:
    await world.decide("Retry 3 times")
    entered: dict[str, asyncio.Event] = {"check": asyncio.Event(), "review": asyncio.Event()}

    async def meet(ask: Ask) -> dict[str, object] | None:
        entered[ask.kind].set()
        async with asyncio.timeout(20):  # each waits for the other
            await asyncio.gather(*(e.wait() for e in entered.values()))
        return None

    world.engine.reviews[W1] = meet
    await world.drive()
    run = await world.run()
    assert (run.state, run.error) == ("pr_open", None)
    assert run.decisions_sha == run.reviewed_sha == run.head_sha


async def test_a_miss_that_a_round_leaves_is_due_again(world: World) -> None:
    rule = await world.decide("Retry 3 times")

    def holds(ask: Ask) -> dict[str, list[dict[str, object]]]:
        [fid] = IDS.findall(part_of(ask.prompt, "The earlier findings"))
        return {str(rule): [difference(ask, fid)]}

    world.script(lambda ask: {str(rule): [difference(ask)]}, holds)
    await world.drive()
    run = await world.run()
    assert (run.state, run.rounds_pre) == ("pr_open", 2)
    [f] = await world.findings()  # the same finding, not a second one
    assert f.state == "fixed"
    assert [IDS.findall(s.prompts[0]) for s in world.engine.of(W1)[1:]] == [[str(f.id)]] * 2


async def test_a_miss_that_holds_up_to_the_cap_stays_open_on_the_pr(world: World) -> None:
    rule = await world.decide("Retry 3 times")

    def holds(ask: Ask) -> dict[str, list[dict[str, object]]]:
        [fid] = IDS.findall(part_of(ask.prompt, "The earlier findings"))
        return {str(rule): [difference(ask, fid)]}

    world.script(lambda ask: {str(rule): [difference(ask)]}, *[holds] * CAP)
    await world.drive()
    run = await world.run()
    assert (run.state, run.error, run.rounds_pre) == ("pr_open", None, 5)
    assert [f.state for f in await world.findings()] == ["open"]
    assert len(world.asks("check")) == 1 + CAP


async def test_an_exception_is_kept_and_waits_for_the_person(world: World, host: Host) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(
        lambda ask: {str(rule): [difference(ask)]},
        answer={"decision": "keep", "reason": "only a person permits it"},
    )

    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed") if t.session.schema is FIX_SCHEMA else await good(t)

    world.engine.scripts[W1] = disputes
    await world.drive()
    run = await world.run()
    assert (run.state, run.rounds_pre) == ("pr_open", 0)
    [f] = await world.findings()
    assert (f.state, f.answer) == ("dispute_rejected", "only a person permits it")
    [ask] = world.asks("answer")
    [given] = found_in(ask.prompt)
    assert given["decision"] == f"- {rule}: Retry 3 times (context: s)"
    assert f"# {W1}: " in ask.prompt and "src/a.py:1 holds it" in ask.prompt
    assert len(world.asks("check")) == 1  # nothing was fixed
    assert f"decision at {PLACE}:1: no retry" in host.body(W1)


async def test_an_accepted_dispute_does_not_come_back(world: World) -> None:
    rule = await world.decide("Retry 3 times")

    def again(ask: Ask) -> dict[str, list[dict[str, object]]]:
        """The agent still sees the first place, and names its finding."""
        rows = found_in(part_of(ask.prompt, "The earlier findings"))
        first = next(r["id"] for r in rows if r["path"] == PLACE)
        return {str(rule): [difference(ask, first)]}

    world.script(
        lambda ask: {str(rule): [difference(ask), difference(ask, path="README.md")]},
        again,
        answer={"decision": "accept", "reason": "it does retry"},
    )

    async def one_of_each(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            return await good(t)
        sha = commit(t.cwd, "src/fix.py", "fix it")[:7]
        answers = [
            {"id": r["id"], "action": "disputed", "commit": "", "evidence": "it retries"}
            if r["path"] == PLACE
            else {"id": r["id"], "action": "fixed", "commit": sha, "evidence": ""}
            for r in found_in(t.prompt)
        ]
        return EngineTurn(
            True, {"answers": answers, "tests": [], "proof": [], "changed_tests": []}, None, {}
        )

    world.engine.scripts[W1] = one_of_each
    await world.drive()
    run = await world.run()
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    assert {f.path: f.state for f in await world.findings()} == {
        PLACE: "dispute_accepted", "README.md": "fixed",
    }  # fmt: skip
    [_, last] = await world.events("decision_check")
    results = last.detail["results"]
    assert isinstance(results, list) and [r["result"] for r in results] == ["obeyed"]


async def test_with_no_decision_no_session_starts(world: World) -> None:
    await world.drive()
    run = await world.run()
    assert run.state == "pr_open" and world.engine.of_kind(W1) == ["review"]
    assert run.decisions_sha == run.head_sha  # nothing to check at this head
    [event] = await world.events("decision_check")  # so the page can say that none applies
    assert (event.actor, event.sha) == ("meridian", run.head_sha)
    assert event.detail == {"full": True, "results": [], "unanswered": {}}


async def test_with_no_binnacle_no_check_is_written(world: World) -> None:
    world.parts.clear()
    await world.drive()
    assert (await world.run()).state == "pr_open"
    assert await world.events("decision_check") == []


async def test_a_check_with_no_answer_fails_the_run_as_the_reviewer_does(world: World) -> None:
    await world.decide("Retry 3 times")

    async def silent(ask: Ask) -> dict[str, object] | EngineTurn | None:
        return EngineTurn(False, None, "overloaded", {}) if ask.kind == "check" else None

    world.engine.reviews[W1] = silent
    dev = await world.drive()
    run = await world.run()
    assert (run.state, run.error) == ("failed", "The reviewer gave no answer: overloaded")
    assert (run.reviewed_sha, run.decisions_sha) == (None, None)

    world.engine.reviews[W1] = clean_review
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await world.run()
    assert (run.state, run.decisions_sha) == ("pr_open", run.head_sha)


@pytest.mark.parametrize("fails", ["check", "review"])
async def test_a_failure_of_one_session_of_the_first_review_closes_the_other(
    world: World, fails: str
) -> None:
    await world.decide("Retry 3 times")
    other_in, cancelled = asyncio.Event(), asyncio.Event()
    never = asyncio.Event()  # held here: else the garbage collector ends the waiting session

    async def one_fails(ask: Ask) -> EngineTurn | None:
        if ask.kind == fails:
            await other_in.wait()
            return EngineTurn(False, None, "overloaded", {})
        other_in.set()
        try:
            await never.wait()  # the failure of the other session cancels it
        finally:
            cancelled.set()
        return None

    world.engine.reviews[W1] = one_fails
    await world.drive()
    run = await world.run()
    assert (run.state, run.error) == ("failed", "The reviewer gave no answer: overloaded")
    assert cancelled.is_set()
    sessions = [s for s in world.engine.reviewers if s.wo == W1]
    assert sorted(s.kind for s in sessions) == ["check", "review"]
    assert all(s.closed for s in sessions)
    assert await world.findings() == [] and await world.events("decision_check") == []
    assert not never.is_set()


async def test_a_first_review_that_starts_again_does_not_get_the_decision_findings(
    world: World,
) -> None:
    rule = await world.decide("Retry 3 times")

    async def review_fails_after_the_check(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind == "check":
            return check_answer(ask, {str(rule): [difference(ask)]})
        async with asyncio.timeout(20):
            while not await world.events("decision_check"):
                await asyncio.sleep(0.01)
        return EngineTurn(False, None, "overloaded", {})

    world.engine.reviews[W1] = review_fails_after_the_check
    dev = await world.drive()
    run = await world.run()
    assert (run.state, run.decisions_sha) == ("failed", None)
    [f] = await world.findings()

    world.script()
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    assert (await world.run()).state == "pr_open"
    last = world.asks("review")[-1]
    assert str(f.id) not in last.prompt and "Retry 3 times" not in last.prompt
    assert [(x.id, x.state) for x in await world.findings()] == [(f.id, "fixed")]


async def test_after_start_again_the_full_check_runs_alone_on_a_new_head(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]})

    world.engine.scripts[W1] = no_fix
    dev = await world.drive()
    before = await world.run()
    assert (before.state, before.rounds_pre) == ("failed", 1)

    await dev.start_again(before.id, operator())  # the coding session commits again
    await dev.wait_idle()
    run = await world.run()
    assert (run.state, run.decisions_sha) == ("pr_open", run.head_sha)
    assert run.decisions_sha != before.decisions_sha
    assert [e.detail["full"] for e in await world.events("decision_check")] == [True, True]
    assert len(world.asks("review")) == 1
    assert [f.state for f in await world.findings()] == ["fixed"]


async def test_after_start_again_the_same_head_is_not_checked_again(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]})

    async def only_once(t: Turn) -> EngineTurn:
        if t.session.schema is SCHEMA and len(world.engine.of(W1)) > 1:
            return answer(t.proof)  # Start again: nothing more to commit
        return await no_fix(t)

    world.engine.scripts[W1] = only_once
    dev = await world.drive()
    before = await world.run()
    assert before.state == "failed"
    await dev.start_again(before.id, operator())
    await dev.wait_idle()
    assert (await world.run()).head_sha == before.head_sha
    assert len(world.asks("check")) == 1
    assert [f.state for f in await world.findings()] == ["open"]


async def test_after_start_again_no_round_is_for_a_discarded_decision(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]})

    async def only_once(t: Turn) -> EngineTurn:
        if t.session.schema is SCHEMA and len(world.engine.of(W1)) > 1:
            return answer(t.proof)  # Start again: nothing more to commit
        return await no_fix(t)

    world.engine.scripts[W1] = only_once
    dev = await world.drive()
    before = await world.run()
    assert (before.state, before.rounds_pre) == ("failed", 1)
    sessions = len(world.engine.of(W1))
    await Discarder(world.binnacle).discard(rule, "Not a decision.", operator())
    await dev.start_again(before.id, operator())
    await dev.wait_idle()
    run = await world.run()
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    [f] = await world.findings()
    assert (f.state, f.closed_sha) == ("fixed", run.head_sha)
    assert len(world.engine.of(W1)) == sessions + 1  # the coding session, no fix session
    assert len(world.asks("check")) == 1


async def test_the_check_after_a_round_reads_the_linked_decisions(world: World) -> None:
    rule = await world.decide("Retry 3 times")
    more = await world.decide("The cap of a retry is 5 s", supplements=[rule])
    other = await world.decide("Use UTC")
    world.script(lambda ask: {str(more): [difference(ask)]})
    await world.drive()
    first, second = world.asks("check")
    assert set(decisions_in(first)) == {str(rule), str(more), str(other)}
    assert set(decisions_in(second)) == {str(rule), str(more)}
    assert f"  - supplemented by {more}" in second.prompt
    assert [f.state for f in await world.findings()] == ["fixed"]


async def test_a_finding_of_a_discarded_decision_is_left_out(world: World) -> None:
    rule, other = await world.decide("Retry 3 times"), await world.decide("Use UTC")
    world.script(
        lambda ask: {str(rule): [difference(ask)], str(other): [difference(ask, path="README.md")]}
    )

    async def discards(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA and len(world.asks("check")) == 1:
            await Discarder(world.binnacle).discard(rule, "Not a decision.", operator())
        return await good(t)

    world.engine.scripts[W1] = discards
    await world.drive()
    run = await world.run()
    assert (run.state, run.rounds_pre) == ("pr_open", 1)  # no more rounds for it
    assert decisions_in(world.asks("check")[1]) == [str(other)]
    assert {f.path: f.state for f in await world.findings()} == {
        PLACE: "open", "README.md": "fixed",
    }  # fmt: skip


async def test_the_coder_the_fixer_and_the_check_read_the_open_deferrals(
    world: World, tmp_path: Path
) -> None:
    rule = await world.decide("Retry 3 times")
    repo = next(r for r in await world.store.repos() if r.name == "api")
    tdd = await make_tdd(world.store)
    [merged] = await world.store.start_development(
        tdd, 1, [replace(new_run("WO-OLD"), repo_id=repo.id)]
    )
    assert await world.store.change_run(merged.id, "waiting", "merged", None)
    [settled] = await world.store.add_findings(
        merged.id, [NewFinding("decision", "important", "no retry")], round=0, sha="h",
        actor="meridian", stage="pr",
    )  # fmt: skip
    await world.store.defer_finding(settled.id, deferral(merged.id, tdd, repo.id, rule), DEFER)
    line = f"- store.py:88, decision {rule}: no retry (reason: a one-off import)"

    world.script(lambda ask: {str(rule): [difference(ask)]})
    await world.drive()
    run = await world.run()
    brief = (folder_of(tmp_path, run) / "brief.md").read_text()
    assert f"### Known exceptions\n\n```\n{line}\n```" in brief
    assert line in part_of(world.engine.of(W1)[1].prompts[0], "The known exceptions")
    for ask in world.asks("check"):
        assert "a one-off import" in part_of(ask.prompt, "The open deferrals")
    assert all("a one-off import" not in a.prompt for a in world.asks("review"))


async def test_a_refused_exception_is_not_disputed_again(world: World) -> None:
    """The agent disputes the refused finding; the repair turn says why, and it fixes the code."""
    rule = await world.decide("Retry 3 times")
    world.script(lambda ask: {str(rule): [difference(ask)]})
    world.engine.scripts[W1] = no_fix
    dev = await world.drive()
    run = await world.run()
    [f] = await world.findings()
    await world.store.set_finding_detail(f.id, f.scenario, {**f.detail, "refused": True})

    async def stubborn(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            return await good(t)
        first = replace(t, prompt=t.session.prompts[0])  # the ids of the round
        return fix_answer(first, "disputed" if t.n == 1 else "fixed")

    world.engine.scripts[W1] = stubborn
    world.script(lambda ask: {str(rule): [difference(ask, str(f.id))]})  # it still holds
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    fixing = world.engine.of(W1)[-1]
    assert '"refused": true' in fixing.prompts[0]
    assert "the owner refused the exception" in fixing.prompts[1]
    assert (await world.run()).state == "pr_open"
    assert [x.state for x in await world.findings()] == ["fixed"]
