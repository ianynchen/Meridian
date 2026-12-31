"""The rounds of an integration run after its pull request (MERIDIAN-158): a system test that is not
stable, a service that is not there, and the findings of the owner past the limit of the rounds."""

from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_earlier_guard import (
    CAP as COMMAND,
)
from test_earlier_guard import (  # noqa: F401
    OLD,
    PAY,
    RAISED,
    Shop,
    cap_test,
    changed,
    other_rule,
    product,
    puts,
    ready_plan,
)
from test_earlier_guard import TEST as CAP_TEST
from test_integration_runs import (  # noqa: F401
    IWO,
    PRICE,
    RENAMED,
    SYS,
    TEST,
    Ask,
    Host,
    LocalDocker,
    Make,
    Script,
    Turn,
    World,
    answered,
    answers,
    ci,
    ci_at,
    commit,
    corrects,
    design,
    docker,
    engine,
    first,
    found_in,
    full,
    gate_tools,
    git,
    host,
    hub,
    make,
    one_repo,
    prices,
    queued,
    remotes,
    report,
    reviewed_all,
    reviewed_prs,
    says,
    service,
    shop,
    systems,
    tickets,
    tools,
    turns,
    write,
    writes,
)

from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService
from meridian.application.development.ports import CAP, DECISION, SCENARIO_TEST, DevRunRow
from meridian.application.identity import operator

#: Red one time for each `../flaky`; `../calls` gets a line for each command.
FLAKY = (
    'sh -c "echo x >> ../calls; if [ -f ../flaky ]; then mv ../flaky ../used; echo flaky; exit 1; fi;'
    f" grep -q 'def price' {PRICE}\""
)


def flaky(t: Turn) -> None:
    (t.cwd.parent / "flaky").write_text("x")


async def says_flaky(t: Turn) -> EngineTurn:
    flaky(t)
    return await says(t)


async def test_the_gate_keeps_the_red_result_of_the_scenario_step(
    full: World,  # noqa: F811
    host: Host,  # noqa: F811
) -> None:
    await full.start(turns(writes(TEST, turn=lambda: report(FLAKY, breaks=[RENAMED])), says_flaky))
    calls = full.clone.parent / "calls"
    before = len(calls.read_text())
    run = await full.noted(host)
    assert await full.sources() == {"owner": ["fixed"], SCENARIO_TEST: ["open"]}
    assert len(calls.read_text()) == before + 2  # one run: the gate runs nothing again
    ci_at(host, run, "success")
    assert run.verdict != "passes"


async def test_a_test_that_is_not_stable_stays_with_the_owner(
    ci: World,  # noqa: F811
    host: Host,  # noqa: F811
) -> None:
    """The dispute has no commit, and the test is green in the next run at the same head."""

    async def disputes(t: Turn) -> EngineTurn:
        return answers(t, "disputed")

    await ci.start(
        turns(writes(TEST, turn=lambda: report(FLAKY, breaks=[RENAMED])), says_flaky, disputes)
    )
    await ci.noted(host)
    assert (await ci.sources())[SCENARIO_TEST] == ["open"]
    await ci.after(host)
    run = await ci.after(host)
    assert (await ci.sources())[SCENARIO_TEST] == ["disputed"]
    assert (run.verdict, ci.agents) == ("has_issues", ["first", "tester", "corrector"])


async def test_a_red_test_before_the_pull_request_stays_red_at_its_head(
    full: World,  # noqa: F811
) -> None:
    async def starts(t: Turn) -> EngineTurn:
        flaky(t)
        commit(t.cwd, TEST)
        return report(FLAKY, breaks=[RENAMED])

    async def gives(t: Turn) -> EngineTurn:
        return answers(t, "other_agent")

    async def repairs(t: Turn) -> EngineTurn:
        changed = report(prices(2)).structured_output
        assert changed is not None
        return answers(t, proof=changed["tests"], breaks=[RENAMED])

    run = await full.start(turns(starts, gives, repairs))
    assert full.agents == ["first", "corrector", "tester"]
    assert (run.state, await full.sources()) == ("pr_open", {SCENARIO_TEST: ["fixed"]})


async def test_an_answered_test_that_is_green_again_does_not_stay_red(
    full: World,  # noqa: F811
    service: AuthoringService,  # noqa: F811
) -> None:
    """Else no agent has a defect to correct, and each start fails."""
    red = report(FLAKY, breaks=[RENAMED])

    async def starts(t: Turn) -> EngineTurn:
        flaky(t)
        commit(t.cwd, TEST)
        return red

    async def disputes(t: Turn) -> EngineTurn:
        return answers(t, "disputed")

    async def red_again(t: Turn) -> EngineTurn:
        flaky(t)
        return red

    async def gives(t: Turn) -> EngineTurn:
        return answers(replace(t, prompt=t.session.prompts[0]), "other_agent")

    async def same(t: Turn) -> EngineTurn:
        return red

    script = turns(starts, disputes, red_again, gives, same)
    await full.start(script)
    await answered(full, service, "The test is right. The machine was busy.")
    assert (await full.again(script)).state == "failed"
    run = await full.again(script)
    assert run.state == "pr_open", run.error


async def test_a_kept_scenario_is_restored_after_the_pull_request(
    ci: World,  # noqa: F811
    host: Host,  # noqa: F811
    service: AuthoringService,  # noqa: F811
    ready_plan: UUID,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:
    remote = remotes / "api.git"
    api = next(r for r in await ci.store.repos() if r.name == "api")
    write(remote, PAY, product(500))
    write(remote, CAP_TEST, cap_test(500))
    pay = Shop(ci.dev, ci.store, service, ci.engine, None, api.id, remote, ci.tmp_path)  # type: ignore[arg-type]
    low = (await service.document(ready_plan)).parent_id
    assert low is not None
    await pay.linked(ready_plan, (await pay.scenario(low))["id"], CAP_TEST, COMMAND)
    pay.said = other_rule()
    ci.engine.reviews[IWO] = pay.judge

    async def raises(t: Turn) -> EngineTurn:
        return answers(t, sha=puts(t, RAISED), changed_tests=changed(CAP_TEST))

    async def the_code(t: Turn) -> EngineTurn:
        assert "The owner answered: No, $500 is the limit." in t.prompt
        return answers(t, sha=puts(t, OLD), changed_tests=changed(CAP_TEST))

    # the first correction changes product code, so the note is for the correction agent
    await ci.start(turns(first(5), corrects, raises, says, the_code))
    run = await ci.noted(host)
    assert (await ci.sources())["earlier-test"] == ["disputed"], run.verdict_reasons
    [thread] = (await service.document_view(low)).open_threads
    await service.reply(thread.id, "No, $500 is the limit.", operator())
    await service.accept_item(thread.id, operator())
    pay.said = other_rule("keep")
    await ci.noted(host)
    assert (await ci.sources())["earlier-test"] == ["open"]
    run = await ci.after(host)
    assert (await ci.sources())["earlier-test"] == ["fixed"]
    assert git(remote, "show", f"{run.branch}:{PAY}") == "cap = 500"
    assert ci.agents == ["first", "corrector", "corrector", "corrector", "corrector"]


def switch(world: World, on: bool) -> None:
    for local in world.dev._services.values():
        local.on = on


async def needs_docker(t: Turn) -> EngineTurn:
    commit(t.cwd)
    test = {"scenario": SYS, "path": TEST, "name": "test_it", "command": prices(2),
            "services": "docker"}  # fmt: skip
    return report(tests=[test], breaks=[RENAMED])


@pytest.mark.parametrize("rounds", [0, CAP])
async def test_a_round_waits_for_docker_and_then_goes_on(
    ci: World,  # noqa: F811
    host: Host,  # noqa: F811
    make: Make,  # noqa: F811
    docker: LocalDocker,  # noqa: F811
    rounds: int,
) -> None:
    ci.dev = make(local_services=True)
    run = await ci.start(turns(needs_docker, says))
    await ci.store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=rounds)
    switch(ci, False)
    run = await ci.noted(host)
    seen = await ci.store.dev_events(run.id)
    for _ in range(CAP + 2):
        run = await ci.after(host)
    assert (run.state, run.rounds_post, ci.sessions) == ("pr_open", rounds, 1)
    assert await ci.store.dev_events(run.id) == seen
    assert (await ci.page())[1] == ["found"]  # the last step at this head
    [failed] = [e for e in seen if e.kind == "failed"]
    why = (
        f"{SYS} needs Docker. Switch on 'Docker and local services in runs' on the Settings page."
        " Meridian then goes on by itself."
    )
    assert failed.detail["reason"] == why

    view = await ci.dev.work_order(ci.tdd, IWO)
    assert view is not None and view.tag.why == why
    assert [r["text"] for r in view.verdict_reasons].count(why) == 1
    assert view.actions.merge is not None and view.actions.merge.on  # the owner can still overrule

    switch(ci, True)
    run = await ci.after(host)
    assert (ci.sessions, run.rounds_post, run.asked) == (2, rounds + 1, False)
    run = await ci.after(host)
    assert (run.verdict, run.verdict_reasons) == ("passes", [])


async def test_each_finding_of_the_owner_past_the_cap_gets_its_round(
    ci: World,  # noqa: F811
    host: Host,  # noqa: F811
) -> None:
    async def not_yet(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "re_review":
            return None
        verdicts = [{"id": i, "verdict": "not_addressed", "note": "no"} for i in ask.ids]
        return {"verdicts": verdicts, "new": []}

    ci.engine.reviews[IWO] = not_yet
    run = await ci.start(turns(first(5), corrects, says, corrects))
    await ci.store.change_run(run.id, "pr_open", "pr_open", None, rounds_post=CAP)
    await ci.finding_after(DECISION, "no retry", TEST)
    await ci.finding_after("reviewer:spec", "a mock", TEST)
    [decision] = await ci.rows(DECISION)
    detail = {"decision_id": str(uuid4()), "decision": "- x", "seen": [], "refused": True}
    await ci.store.set_finding_detail(decision.id, "no retry", detail)

    def given() -> list[str]:
        return [f["source"] for f in found_in(ci.prompts[-1])]

    run = await ci.noted(host)
    assert (ci.agents[2:], run.rounds_post, run.asked) == (["tester"], CAP + 1, True)
    assert sorted(given()) == [DECISION, "reviewer:spec"]  # all the work of this agent
    run = await ci.after(host)
    assert (ci.agents[3:], run.rounds_post, run.asked) == (["corrector"], CAP + 2, False)
    assert "owner" in given()
    run = await ci.after(host)  # each had its round, also when the reviewer is not satisfied
    assert (len(ci.agents), run.rounds_post, run.verdict) == (4, CAP + 2, "has_issues")


async def test_a_retry_gives_a_disputed_check_to_the_agent_that_can_correct_it(
    full: World,  # noqa: F811
    host: Host,  # noqa: F811
) -> None:
    """The test agent got the finding and disputed it: the fault is in the product."""
    run: DevRunRow = await full.start(turns(first(5), corrects, corrects))
    await full.finding_after("gate:check", "`make check` failed", PRICE)
    [f] = await full.rows("gate:check")
    handed = {"taker": "tester", "handed_over": "the test is wrong"}
    await full.store.set_finding_detail(f.id, f.scenario, handed)
    await full.store.set_finding(f.id, "disputed", dispute="the test is right")
    run = await full.after(host)
    assert run.verdict == "has_issues"
    await full.dev.retry(full.tdd, IWO, operator())
    await full.end()
    assert full.agents == ["first", "corrector", "corrector"]
