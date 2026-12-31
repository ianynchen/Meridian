"""The guard for the tests of earlier scenarios (MERIDIAN-294) before the pull request, through the
real service, store, documents and clone, with a scripted engine. The tests are shell scripts, so
that the fake sandbox runs them for real."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from test_development_service import (  # noqa: F401
    FIX_SCHEMA,
    Ask,
    FakeEngine,
    Host,
    Make,
    Script,
    Tools,
    Turn,
    answer,
    brief_of,
    commit,
    engine,
    found_in,
    gate_tools,
    git,
    host,
    important,
    make,
    one_repo,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    tools,
    view_of,
)
from test_development_store import make_tdd, new_run
from test_integration_plan_checks import IWO, SYS, Integration, design, latest  # noqa: F401
from test_integration_runs import (  # noqa: F401
    World,
    answers,
    costs,
    first,
    full,
    prices,
    report,
    turns,
    write,
)
from test_low_level_state import C1, C2, C3, edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, a_plan, three

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import earlier_tests_system
from meridian.application.authoring import AuthoringService
from meridian.application.development.ports import DevRunRow, FindingRow, NewEvent
from meridian.application.development.service import DevelopmentRefused, DevelopmentService
from meridian.application.identity import operator

PAY, TEST = "src/pay.py", "tests/test_pay.py"
CAP = f"sh {TEST}"
WHY = "Premium customers get a higher limit."


def product(cap: int, name: str = "cap") -> str:
    return f"{name} = {cap}\n"


def cap_test(cap: int, name: str = "cap") -> str:
    return f"test_refund_cap() {{\n  grep -q '{name} = {cap}' {PAY}\n}}\ntest_refund_cap\n"


type Said = Mapping[str, object]


@dataclass
class Shop:
    dev: DevelopmentService
    store: MeridianStore
    service: AuthoringService
    engine: FakeEngine
    ready: Integration
    repo: UUID
    remote: Path
    tmp_path: Path
    said: Callable[[Ask], Said] | None = None  # what the judge says about each scenario
    judged: list[Ask] = field(default_factory=list)

    async def linked(
        self, plan: UUID, scenario: str, path: str = TEST, command: str = CAP,
        moved: str | None = None, merged: datetime | None = None,
    ) -> None:  # fmt: skip
        """A merged run of the repo with the test of this scenario; `moved`: its place then."""
        n = len(await self.store.merged_tests(self.repo))
        other = await make_tdd(self.store, f"Other {n}")
        [run] = await self.store.start_development(
            other, 1, [replace(new_run(f"WO-OLD-{n}", plan), repo_id=self.repo)]
        )
        place = {"scenario": scenario, "path": path, "name": "test_refund_cap", "command": command}
        if moved:
            found = place | {"path": moved, "command": f"sh {moved}", "result": "proves"}
            holder = (await self.service.document(plan)).parent_id
            await self.store.add_event(run.id, NewEvent(
                "meridian", "earlier_tests",
                detail={"results": [found | {"document_id": str(holder)}]},
            ))  # fmt: skip
        assert await self.store.change_run(
            run.id, "waiting", "merged", NewEvent("meridian", "merged"),
            report={"tests": [place]}, merged_at=merged or datetime(2026, 1, 1 + n, tzinfo=UTC),
        )  # fmt: skip

    async def scenario(self, low: UUID) -> dict[str, Any]:
        return dict((await latest(self.store, low)).structured["integration-scenarios"][0])

    async def judge(self, ask: Ask) -> dict[str, object] | None:
        if ask.system != earlier_tests_system():
            return None
        self.judged.append(ask)
        assert self.said is not None
        rows = []
        for part in ask.prompt.split("## Scenario ")[1:]:
            ids = dict(
                line.split(": ", 1) for line in part.splitlines()
                if line.startswith(("document_id: ", "scenario: "))
            )  # fmt: skip
            rows.append(BLANK | ids | self.said(replace(ask, prompt=part)))
        return {"results": rows}

    async def start(self, script: Script) -> DevRunRow:
        self.engine.scripts[W1] = script
        self.engine.reviews.setdefault(W1, self.judge)
        await self.dev.start_wave(self.ready.tdd, 1, operator())
        return await self.end()

    async def again(self, script: Script | None = None) -> DevRunRow:
        if script:
            self.engine.scripts[W1] = script
        await self.dev.start_again((await self.run()).id, operator())
        return await self.end()

    async def end(self) -> DevRunRow:
        await self.dev.wait_idle()
        return await self.run()

    async def run(self) -> DevRunRow:
        return await run_of(self.store, self.ready.tdd, W1)

    async def reply(self, text: str) -> None:
        run = await self.run()
        assert run.state == "stopped" and run.gap_thread_id is not None, run.error
        await self.service.reply(run.gap_thread_id, text, operator())
        await self.service.accept_item(run.gap_thread_id, operator())

    async def question(self) -> str:
        run = await self.run()
        assert run.state == "stopped" and run.gap_document_id is not None, run.error
        [asked] = [
            m for m in await self.service.thread_messages(run.gap_document_id)
            if m.thread_id == run.gap_thread_id
        ]  # fmt: skip
        return asked.body

    async def found(self) -> list[FindingRow]:
        rows = await self.store.findings((await self.run()).id)
        return [f for f in rows if f.source == "earlier-test"]

    async def results(self) -> list[list[str]]:
        """The results of each check."""
        events = await self.store.dev_events((await self.run()).id)
        detail: list[Any] = [e.detail["results"] for e in events if e.kind == "earlier_tests"]
        return [[r["result"] for r in rows] for rows in detail]


BLANK = {"path": "", "name": "", "command": "", "scenario_quote": "", "test_quote": "",
         "note": "It accepts $900.", "owner": None}  # fmt: skip
PLACE = {"path": TEST, "name": "test_refund_cap", "command": CAP}


def other_rule(owner: str | None = None, quote: str = "cap = 1000") -> Callable[[Ask], Said]:
    return lambda ask: PLACE | {
        "result": "other_rule", "scenario_quote": "expected: E.", "test_quote": quote,
        "owner": owner,
    }  # fmt: skip


def gives(result: str, owner: str | None = None, **place: str) -> Callable[[Ask], Said]:
    found = {} if result == "no_test" else PLACE | place
    return lambda ask: found | {"result": result, "owner": owner}


@pytest.fixture
async def pay(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    service: AuthoringService, remotes: Path, tmp_path: Path,  # noqa: F811
) -> Shop:  # fmt: skip
    """An earlier work order of the Store component gave the refund cap and its test, in api."""
    remote = remotes / "api.git"
    write(remote, PAY, product(500))
    write(remote, TEST, cap_test(500))
    api = next(r for r in await meridian_store.repos() if r.name == "api")
    made = Shop(make(), meridian_store, service, engine, ready, api.id, remote, tmp_path)
    [plan] = await service.children_of(ready.low[C2])
    await made.linked(plan.id, (await made.scenario(ready.low[C2]))["id"])
    return made


def changed(*paths: str) -> list[dict[str, str]]:
    return [{"path": p, "name": "test_refund_cap", "why": WHY} for p in paths]


def works(files: Mapping[str, str | None], *paths: str) -> Script:
    """A session that writes these files (None: deletes) and gives the reason for `paths`."""

    async def script(t: Turn) -> EngineTurn:
        sha = puts(t, files)
        if t.session.schema is FIX_SCHEMA:
            rows = [{"id": f["id"], "action": "fixed", "commit": sha[:7], "evidence": ""}
                    for f in found_in(t.prompt)]  # fmt: skip
            said = {"answers": rows, "tests": [], "proof": [], "changed_tests": changed(*paths)}
            return EngineTurn(True, said, None, {"input_tokens": 10})
        commit(t.cwd)
        return answer(t.proof, changed_tests=changed(*paths))

    return script


def puts(t: Turn, files: Mapping[str, str | None]) -> str:
    for path, text in files.items():
        file = t.cwd / path
        if text is None:
            git(t.cwd, "rm", "-q", path)
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
            git(t.cwd, "add", path)
    git(t.cwd, "commit", "-q", "--allow-empty", "-m", "work")
    return git(t.cwd, "rev-parse", "HEAD")


RAISED = {PAY: product(1000), TEST: cap_test(1000)}
OLD = {PAY: product(500), TEST: cap_test(500)}


async def test_a_changed_rule_stops_the_run_with_one_question(
    pay: Shop,
    host: Host,  # noqa: F811
) -> None:
    pay.said = other_rule()
    run = await pay.start(works(RAISED, TEST))
    low = pay.ready.low[C2]
    scenario, title = await pay.scenario(low), (await pay.service.document(low)).title
    assert (run.state, run.gap_document_id) == ("stopped", low), run.error
    assert not any(o["head"] == run.branch for o in host.opened)
    assert run.gap_thread_id is not None and run.stop_reason is not None
    thread = await pay.service.thread(run.gap_thread_id)
    assert (thread.block_id, thread.severity) == (scenario["block_id"], "blocking")
    assert run.stop_reason.startswith(f"Waiting on {title}: Which one is right, the scenario or")
    assert await pay.question() == (
        f'Which one is right, the scenario or the new test? {scenario["id"]} says: "expected: E.".'
        ' The test `test_refund_cap` now has: "cap = 1000". It accepts $900. The coding agent says:'
        f' "{WHY}"\n\nThe work order: {W1} (Serve)'
    )
    assert [a.kind for a in pay.engine.asks if a.wo == W1] == ["answer"]  # no review yet
    [ask] = pay.judged
    assert ask.profile == "opus"
    for part in (
        "exit 1",
        f"test_refund_cap: {WHY}",
        cap_test(500),
        cap_test(1000),
        "expected: E.",
    ):
        assert part in ask.prompt
    assert (await pay.results(), await pay.found()) == ([["other_rule"]], [])

    with pytest.raises(DevelopmentRefused, match=f"Waiting on {title}"):
        await pay.again()
    await pay.reply("The scenario is right.")
    [row] = [r for r in (await view_of(pay.dev, pay.ready.tdd)).runs if r.work_order == W1]
    assert row.tag.why == f"The item on {title} is closed"


async def test_a_run_that_touches_no_linked_file_has_no_trace_of_the_guard(pay: Shop) -> None:
    run = await pay.start(works({PAY: product(500) + "fee = 1\n"}))
    assert (run.state, await pay.results(), pay.judged) == ("pr_open", [], [])


async def test_a_new_test_in_the_same_file_is_held(pay: Shop) -> None:
    more = cap_test(500) + "test_fee() {\n  true\n}\n"
    run = await pay.start(works({TEST: more}, TEST))
    assert (run.state, await pay.results(), pay.judged) == ("pr_open", [["held"]], []), run.error


async def test_a_renamed_product_function_asks_nothing_and_the_answer_is_used_again(
    pay: Shop,
) -> None:
    pay.said = gives("proves")
    reviews = 0

    async def one_finding(ask: Ask) -> dict[str, object] | None:
        nonlocal reviews
        if ask.kind == "review":
            reviews += 1
            return {"spec": [], "findings": [important(ask)]}
        return await pay.judge(ask)

    pay.engine.reviews[W1] = one_finding
    renames = works({PAY: product(500, "limit"), TEST: cap_test(500, "limit")}, TEST)

    async def script(t: Turn) -> EngineTurn:
        fix = t.session.schema is FIX_SCHEMA
        return await (works({"src/fee.py": "fee = 1\n"}) if fix else renames)(t)

    run = await pay.start(script)
    assert (run.state, run.rounds_pre, reviews) == ("pr_open", 1, 1), run.error
    assert await pay.results() == [["proves"], ["proves"]]
    assert len(pay.judged) == 1


async def test_a_moved_test_is_checked_at_its_new_place(pay: Shop) -> None:
    moved = "tests/test_limits.py"
    write(pay.remote, moved, cap_test(500))
    [plan] = await pay.service.children_of(pay.ready.low[C2])
    await pay.linked(plan.id, (await pay.scenario(pay.ready.low[C2]))["id"], moved=moved)
    pay.said = lambda ask: other_rule()(ask) | {"path": moved}  # type: ignore[operator]
    run = await pay.start(works({PAY: product(1000), moved: cap_test(1000)}, moved))
    assert (run.state, await pay.results()) == ("stopped", [["other_rule"]]), run.error


async def test_a_test_that_merged_after_the_start_of_the_run_is_not_an_earlier_one(
    pay: Shop,
) -> None:
    [plan] = await pay.service.children_of(pay.ready.low[C2])
    scenario = (await pay.scenario(pay.ready.low[C2]))["id"]
    later = datetime.now(UTC) + timedelta(days=1)
    await pay.linked(plan.id, scenario, "tests/test_later.py", merged=later)
    pay.said = other_rule()
    run = await pay.start(works(RAISED, TEST))
    assert (run.state, await pay.results()) == ("stopped", [["other_rule"]]), run.error


async def test_a_deleted_test_is_a_finding_that_closes_when_another_file_has_the_test(
    pay: Shop,
) -> None:
    new = "tests/test_refunds.py"

    def said(ask: Ask) -> Said:
        there = (ask.clone / new).exists()
        return gives("proves", path=str(ask.clone / new))(ask) if there else gives("no_test")(ask)

    pay.said = said

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            return await works({TEST: None}, TEST)(t)
        rows = found_in(t.prompt)
        assert any("The change removed the test of" in f["scenario"] for f in rows)
        turn = await works({new: cap_test(500)}, TEST)(t)
        assert turn.structured_output is not None
        for f, said in zip(rows, turn.structured_output["answers"], strict=True):
            if f["source"] == "weakened-check":  # the deleted file: it stays deleted
                said |= {"action": "disputed", "commit": "", "evidence": "It moved."}
        return turn

    run = await pay.start(script)
    assert (run.state, run.rounds_pre) == ("pr_open", 1), run.error
    assert [(f.state, f.severity) for f in await pay.found()] == [("fixed", "important")]
    assert await pay.results() == [["no_test"], ["proves"]]
    events = await pay.store.dev_events(run.id)
    last: Any = [e for e in events if e.kind == "earlier_tests"][-1].detail["results"]
    assert last[0]["path"] == new  # an agent can give the full path in its clone


async def test_a_dispute_about_a_lost_test_goes_to_the_owner_on_the_pull_request(pay: Shop) -> None:
    pay.said = gives("no_test")

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            return await works({TEST: None}, TEST)(t)
        return answers(t, "disputed")

    run = await pay.start(script)
    assert (run.state, [f.state for f in await pay.found()]) == ("pr_open", ["disputed"])
    assert len(pay.judged) == 1  # the same head


async def test_the_coder_restores_a_scenario_that_the_owner_kept(pay: Shop, make: Make) -> None:  # noqa: F811
    """Also after a stop of Meridian between the answer and the press."""
    pay.said = other_rule()
    await pay.start(works(RAISED, TEST))
    await pay.reply("No, $500 is the limit.")
    await pay.dev.aclose()
    pay.dev = make()
    pay.said = other_rule("keep")

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            assert "Answer: No, $500 is the limit." in brief_of(pay.tmp_path, await pay.run())
            return answer(t.proof, changed_tests=changed(TEST))
        if t.n == 1:
            return answers(t, "disputed")
        assert "the owner refused the exception" in t.prompt
        return await works(OLD, TEST)(replace(t, prompt=t.session.prompts[0]))

    run = await pay.again(script)
    assert (run.state, run.rounds_pre) == ("pr_open", 1), run.error
    assert "No, $500 is the limit." in pay.judged[-1].prompt
    assert len(pay.judged) == 2
    [found] = await pay.found()
    scenario = (await pay.scenario(pay.ready.low[C2]))["id"]
    assert found.state == "fixed" and found.detail["refused"] is True
    for part in (scenario, "expected: E.", "test_refund_cap", "The owner answered: No, $500 is"):
        assert part in found.scenario
    # the file is as before the run: the new event takes the old place away
    assert await pay.results() == [["other_rule"], ["other_rule"], []]


async def test_a_kept_scenario_that_another_test_proves_lets_the_run_go_on(pay: Shop) -> None:
    pay.said = other_rule()
    await pay.start(works(RAISED, TEST))
    await pay.reply("No, $500 is the limit.")

    def said(ask: Ask) -> Said:
        right = "cap = 500" in (ask.clone / PAY).read_text()
        return (gives("proves", "keep") if right else other_rule("keep"))(ask)

    pay.said = said
    stricter = cap_test(500).replace("test_refund_cap", "test_strict_cap")

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            return answer(t.proof, changed_tests=changed(TEST))
        return await works({PAY: product(500), TEST: stricter}, TEST)(t)

    run = await pay.again(script)
    assert (run.state, run.rounds_pre) == ("pr_open", 1), run.error
    assert [f.state for f in await pay.found()] == ["fixed"]
    assert await pay.results() == [["other_rule"], ["other_rule"], ["proves"]]


@pytest.mark.parametrize("result", ["other_rule", "no_test"])
async def test_the_new_rule_with_the_old_text_stops_the_run_again(pay: Shop, result: str) -> None:
    pay.said = other_rule()
    await pay.start(works(RAISED, TEST))
    await pay.reply("The new rule is right.")
    pay.said = other_rule("new_rule") if result == "other_rule" else gives(result, "new_rule")
    files: dict[str, str | None] = {} if result == "other_rule" else {TEST: None}
    run = await pay.again(works(files, TEST))
    low = pay.ready.low[C2]
    scenario, title = await pay.scenario(low), (await pay.service.document(low)).title
    asked = await pay.question()
    assert asked.startswith(f'You said that the new rule is right. {title} still says: "')
    assert "expected: E." in asked
    assert f"Correct {scenario['id']} there, ratify it, and press Start again." in asked
    assert (run.state, await pay.found()) == ("stopped", [])

    await pay.reply("I will correct it.")
    run = await pay.again(works({}, TEST))
    assert run.state == "stopped"
    assert "The new rule is right. I will correct it." in pay.judged[-1].prompt


async def test_a_corrected_document_of_another_project_ends_the_question(pay: Shop) -> None:
    other = (await three(pay.service, pay.store)).low[C3]
    plan = await a_plan(pay.service, pay.store, other)
    path = "tests/test_other.py"
    write(pay.remote, path, cap_test(500))
    scenario = await pay.scenario(other)
    await pay.linked(plan, scenario["id"], path, f"sh {path}")
    pay.said = lambda ask: other_rule()(ask) | {"path": path}  # type: ignore[operator]
    run = await pay.start(works({PAY: product(1000), path: cap_test(1000)}, path))
    assert (run.state, run.gap_document_id) == ("stopped", other), run.error
    await edit(pay.service, pay.store, other, "integration-scenarios", 0, expected="$1000.")
    title = (await pay.service.document(other)).title
    with pytest.raises(DevelopmentRefused, match=f"^Ratify {title} first$"):
        await pay.again()
    await ratify(pay.service, pay.store, other)
    pay.said = gives("proves", path=path)
    run = await pay.again(works({}, path))
    assert (run.state, await pay.results()) == ("pr_open", [["other_rule"], ["proves"]]), run.error
    prompt = pay.judged[-1].prompt
    assert "expected: $1000." in prompt and "The answer of the owner" not in prompt


async def test_two_documents_are_asked_about_one_at_a_time(pay: Shop) -> None:
    [web] = await pay.service.children_of(pay.ready.low[C3])
    await pay.linked(web.id, (await pay.scenario(pay.ready.low[C3]))["id"])
    pay.said = other_rule()
    one = await pay.start(works(RAISED, TEST))
    assert len(pay.judged) == 1
    await pay.reply("No, $500 is the limit.")
    pay.said = lambda ask: other_rule("keep" if "The answer of the owner" in ask.prompt else None)(
        ask
    )
    two = await pay.again(works({}, TEST))
    assert one.gap_document_id != two.gap_document_id
    assert {one.gap_document_id, two.gap_document_id} == {
        pay.ready.low[C2], pay.ready.low[C3],
    }  # fmt: skip
    # only the scenario with an answer went to the judge again
    assert pay.judged[-1].prompt.count("scenario: ") == 1 and len(await pay.found()) == 1


async def test_a_question_that_the_document_refuses_fails_the_run(
    pay: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def busy(*a: object, **kw: object) -> object:
        raise RuntimeError("an agent works on the document")

    monkeypatch.setattr(pay.service, "raise_items", busy)
    pay.said = other_rule()
    run = await pay.start(works(RAISED, TEST))
    why = "an agent works on the document"
    text = f"Meridian cannot raise the question about an earlier scenario: {why}"
    assert (run.state, run.error) == ("failed", text)


async def test_a_judge_with_no_answer_fails_the_run(pay: Shop) -> None:
    pay.said = gives("proves", path="tests/gone.py")
    run = await pay.start(works(RAISED, TEST))
    assert run.state == "failed" and run.error is not None
    assert "the check of the earlier tests gave no answer" in run.error
    assert (await pay.results(), await pay.found()) == ([], [])


async def test_a_system_scenario_is_asked_about_on_its_flow(pay: Shop) -> None:
    path = "tests/test_system.py"
    write(pay.remote, path, cap_test(500))
    await pay.linked(pay.ready.plan, SYS, path, f"sh {path}")
    pay.said = lambda ask: other_rule()(ask) | {  # type: ignore[operator]
        "path": path, "scenario_quote": "expected: The order.",
    }  # fmt: skip
    run = await pay.start(works({PAY: product(1000), path: cap_test(1000)}, path))
    assert (run.state, run.gap_document_id) == ("stopped", pay.ready.tdd), run.error
    [flow] = (await latest(pay.store, pay.ready.tdd)).structured["key-flows"]
    assert run.gap_thread_id is not None
    assert (await pay.service.thread(run.gap_thread_id)).block_id == flow["block_id"]
    [stop] = [e for e in await pay.store.dev_events(run.id) if e.kind == "stopped"]
    earlier: Any = stop.detail["earlier"]
    assert (earlier["document_id"], earlier["scenarios"]) == (str(pay.ready.plan), [SYS])


async def test_an_integration_run_asks_and_its_two_agents_restore_the_test(
    full: World,  # noqa: F811
    service: AuthoringService,  # noqa: F811
    ready_plan: UUID,
    remotes: Path,  # noqa: F811
) -> None:
    remote = remotes / "api.git"
    api = next(r for r in await full.store.repos() if r.name == "api")
    write(remote, PAY, product(500))
    write(remote, TEST, cap_test(500))
    pay = Shop(full.dev, full.store, service, full.engine, None, api.id, remote, full.tmp_path)  # type: ignore[arg-type]
    low = (await service.document(ready_plan)).parent_id
    assert low is not None
    await pay.linked(ready_plan, (await pay.scenario(low))["id"])
    pay.said = other_rule()
    full.engine.reviews[IWO] = pay.judge

    async def raises(t: Turn) -> EngineTurn:
        costs(t, 5)
        return answers(t, sha=puts(t, RAISED), changed_tests=changed(TEST))

    async def reads(t: Turn) -> EngineTurn:
        assert "Answer: No, $500 is the limit." in brief_of(full.tmp_path, await full.run())
        return report(prices(5), breaks=[BROKEN], changed_tests=changed(TEST))

    async def gives_away(t: Turn) -> EngineTurn:
        if t.n == 1:
            return answers(t, "disputed")
        assert "the owner refused the exception" in t.prompt
        return answers(replace(t, prompt=t.session.prompts[0]), "other_agent")

    async def the_test(t: Turn) -> EngineTurn:
        return answers(t, sha=puts(t, {TEST: cap_test(500)}), changed_tests=changed(TEST))

    first_two = [first(5), raises]
    run = await full.start(turns(*first_two))
    assert (run.state, run.gap_document_id) == ("stopped", low), run.error
    assert run.gap_thread_id is not None
    await service.reply(run.gap_thread_id, "No, $500 is the limit.", operator())
    await service.accept_item(run.gap_thread_id, operator())
    pay.said = other_rule("keep", "grep")
    run = await full.again(turns(*first_two, reads, gives_away, the_test))
    assert (run.state, (await full.sources())["earlier-test"]) == ("pr_open", ["fixed"]), run.error
    # the test has the old rule again, so the check command of the gate finds a product that has not
    assert full.agents == ["first", "corrector", "first", "corrector", "tester"]


BROKEN = {"scenario": SYS, "path": "src/price.py", "old": "def price", "new": "def cost",
           "why": "w"}  # fmt: skip


@pytest.fixture
async def ready_plan(queued: Integration, service: AuthoringService) -> UUID:  # noqa: F811
    return (await service.children_of(queued.low[C1]))[0].id
