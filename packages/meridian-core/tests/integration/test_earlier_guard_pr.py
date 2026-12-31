"""The guard for the tests of earlier scenarios (MERIDIAN-294) in the rounds after the pull request,
through the real service, store, documents and clone, with a scripted engine and code host."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_development_service import (  # noqa: F401
    Ask,
    Host,
    Script,
    Turn,
    engine,
    gate_tools,
    git,
    green,
    host,
    make,
    ready,
    remotes,
    reviewed_prs,
    tools,
)
from test_earlier_guard import (  # noqa: F401
    OLD,
    PAY,
    RAISED,
    TEST,
    WHY,
    Said,
    Shop,
    cap_test,
    gives,
    other_rule,
    pay,
    product,
    works,
)
from test_integration_plan_checks import design  # noqa: F401
from test_integration_runs import write
from test_low_level_state import C2, C3, edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.application.assistants.engine import EngineTurn
from meridian.application.development.ports import DevRunRow
from meridian.application.identity import operator
from meridian.application.ports import ThreadRow

NEW = "tests/test_refunds.py"


class Pull:
    """The open pull request of a run whose first change is harmless."""

    def __init__(self, pay: Shop, host: Host) -> None:  # noqa: F811
        self.pay, self.host = pay, host

    async def poll(self, **pull: object) -> DevRunRow:
        """One poll at the head, and the round that it starts."""
        run = await self.pay.run()
        assert run.pr_number is not None
        self.host.states[run.pr_number] = replace(green(run), **pull)  # type: ignore[arg-type]
        await self.pay.dev.poll_once()
        return await self.pay.end()

    async def round(self, script: Script, note: str = "Do this.") -> DevRunRow:
        """A note of the owner, and its round."""
        run = await self.pay.run()
        assert run.pr_number is not None
        self.host.states[run.pr_number] = green(run)
        self.pay.engine.scripts[W1] = script
        await self.pay.dev.add_note(self.pay.ready.tdd, W1, note, operator())
        return await self.pay.end()

    async def note(self, files: dict[str, str], *paths: str) -> DevRunRow:
        """The same with a round that writes `files`, then the poll of the new head."""
        await self.round(works(files, *paths))
        return await self.poll()

    async def asked(self, component: str = C2) -> list[ThreadRow]:
        """The questions of the coding agent on the document of the component."""
        service = self.pay.service  # noqa: F811
        messages = await service.thread_messages(self.pay.ready.low[component])
        ids = dict.fromkeys(m.thread_id for m in messages if m.author == "agent:coder")
        return [await service.thread(i) for i in ids]

    async def answer(self, text: str) -> None:
        [thread] = await self.asked()
        await self.pay.service.reply(thread.id, text, operator())
        await self.pay.service.accept_item(thread.id, operator())

    def remote_head(self, run: DevRunRow) -> str:
        return git(self.pay.remote, "rev-parse", run.branch)


@pytest.fixture
async def pull(pay: Shop, host: Host) -> Pull:  # noqa: F811
    run = await pay.start(works({"src/fee.py": "fee = 1\n"}))
    assert run.state == "pr_open", run.error
    pay.said = other_rule()
    return Pull(pay, host)


async def test_a_changed_rule_waits_for_the_owner_and_starts_no_round(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    run = await pull.note(RAISED, TEST)
    low = pay.ready.low[C2]
    scenario, title = await pay.scenario(low), (await pay.service.document(low)).title
    assert (run.state, run.verdict, run.rounds_post) == ("pr_open", "has_issues", 1), run.error
    assert pull.remote_head(run) == run.head_sha
    [found] = await pay.found()
    assert (found.state, found.stage, found.severity) == ("disputed", "pr", "important")
    assert (found.dispute, found.raised_sha) == (WHY, run.head_sha)
    assert found.scenario.endswith(
        'To keep the scenario, press "Add a note" on this work order and write which rule to put'
        f" back. To accept the new rule, correct {scenario['id']} in {title} and ratify it. Then"
        ' press "Merge" on this work order.'
    )
    for part in (scenario["id"], title, "Expected: E.", "test_refund_cap", "cap = 1000"):
        assert part in found.scenario
    [thread] = await pull.asked()
    assert (thread.state, thread.severity) == ("open", "blocking")
    assert thread.block_id == scenario["block_id"]
    [asked] = [m for m in await pay.service.thread_messages(low) if m.thread_id == thread.id]
    assert asked.body == (
        f'Which one is right, the scenario or the new test? {scenario["id"]} says: "Serves.'
        ' Given: G. Input: I. Expected: E." The test `test_refund_cap` now has: "cap = 1000". It accepts $900. The coding agent says:'
        f' "{WHY}" An answer here starts no round by itself. The finding on the page of the work'
        f" order says what to do next.\n\nThe work order: {W1} (Serve)"
    )
    assert await pay.results() == [["other_rule"]]

    sessions = len(pay.engine.of(W1))
    run = await pull.poll()
    assert (run.verdict, len(pay.engine.of(W1))) == ("has_issues", sessions)
    # a round with another subject: the same answer, and no second question
    run = await pull.note({"src/more.py": "x = 1\n"})
    assert (run.verdict, run.rounds_post, len(pay.judged)) == ("has_issues", 2, 1)
    assert [f.state for f in await pay.found()] == ["disputed"]
    assert len(await pull.asked()) == 1


async def test_a_note_to_restore_the_rule_closes_the_finding(pull: Pull) -> None:
    await pull.note(RAISED, TEST)
    run = await pull.note(OLD, TEST)
    [found] = await pull.pay.found()
    assert (found.state, found.closed_sha) == ("fixed", run.head_sha)
    assert (run.verdict, await pull.pay.results()) == ("passes", [["other_rule"], ["held"]])


async def test_merge_anyway_leaves_the_question_open(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    run = await pull.note(RAISED, TEST)
    assert run.head_sha is not None
    await pay.dev.merge(pay.ready.tdd, W1, sha=run.head_sha, overrule=True, actor=operator())
    assert (await pay.end()).state == "merged"
    assert [f.state for f in await pay.found()] == ["overruled"]
    assert [t.state for t in await pull.asked()] == ["open"]


async def test_a_refused_push_writes_nothing(pull: Pull, tmp_path: Path) -> None:
    pay, before = pull.pay, await pull.pay.run()  # noqa: F811

    async def races(t: Turn) -> EngineTurn:
        other = tmp_path / "owner"
        git(tmp_path, "clone", "-q", "-b", before.branch, str(pay.remote), str(other))
        write(other, "docs/owner.md", "mine\n")
        git(other, "push", "-q", "origin", before.branch)
        return await works(RAISED, TEST)(t)

    run = await pull.round(races)
    assert (run.state, run.head_sha, len(pay.judged)) == ("pr_open", before.head_sha, 1)
    [*_, push] = [e for e in await pay.store.dev_events(run.id) if e.kind == "push"]
    assert push.detail["rejected"] is True
    assert (await pay.found(), await pay.results(), await pull.asked()) == ([], [], [])


async def test_the_change_of_another_work_order_in_a_base_merge_is_not_of_this_run(
    pull: Pull,
) -> None:
    pay = pull.pay  # noqa: F811
    for path, text in (RAISED | {"src/fee.py": "fee = 2\n"}).items():
        write(pay.remote, path, text)
    before = await pay.run()
    pay.engine.scripts[W1] = works({"src/fee.py": "fee = 3\n"})
    run = await pull.poll(mergeable=False, mergeable_state="dirty")
    assert (run.rounds_post, pull.remote_head(run)) == (1, run.head_sha) != (0, before.head_sha)
    assert git(pay.remote, "show", f"{run.branch}:{PAY}") == "cap = 1000"
    assert (await pay.found(), await pay.results(), pay.judged) == ([], [], [])


LATER = "test_later() {\n  true\n}\ntest_later\n"


async def merged_later(pay: Shop) -> str:  # noqa: F811
    """Another work order of the wave, merged after the fork of this run, added its test to the same
    file. Gives its scenario."""
    write(pay.remote, TEST, cap_test(500) + LATER)
    low = pay.ready.low[C3]
    [plan] = await pay.service.children_of(low)
    scenario = str((await pay.scenario(low))["id"])
    command = f"grep -q test_later {TEST}"
    await pay.linked(
        plan.id, scenario, command=command, merged=datetime.now(UTC), name="test_later"
    )
    pay.said = gives("no_test")
    return scenario


def explains_late(files: dict[str, str]) -> Script:
    """A round that gives the reason for its change of the test file only when Meridian asks."""

    async def script(t: Turn) -> EngineTurn:
        first = replace(t, prompt=t.session.prompts[0])
        return await works(files, *([TEST] if t.n > 1 else []))(first)

    return script


async def test_a_test_that_merged_after_the_fork_is_not_an_earlier_one(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    scenario = await merged_later(pay)
    await pull.round(explains_late({TEST: "# mine\n" + cap_test(500)}))
    run = await pull.poll()
    # the event has no place for the other scenario, so its link stays
    assert (await pay.results(), pay.judged) == ([["held"]], [])
    assert (await pay.found(), run.verdict) == ([], "passes")
    repair = pay.engine.of(W1)[-1].prompts[1]
    assert (await pay.scenario(pay.ready.low[C2]))["id"] in repair and scenario not in repair


async def test_a_test_that_a_base_merge_brought_is_an_earlier_one(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    write(pay.remote, "src/fee.py", "fee = 2\n")  # the conflict
    scenario = await merged_later(pay)
    # the round that ends the merge takes the test of the other run away
    files = {"src/fee.py": "fee = 3\n", TEST: "# mine\n" + cap_test(500)}
    pay.engine.scripts[W1] = explains_late(files)
    run = await pull.poll(mergeable=False, mergeable_state="dirty")
    assert run.rounds_post == 1, run.error
    assert scenario in pay.engine.of(W1)[-1].prompts[1]
    assert await pay.results() == [["held", "no_test"]]
    assert [(f.state, f.detail["scenario"]) for f in await pay.found()] == [("open", scenario)]


async def test_a_question_that_the_document_refuses_is_raised_by_the_next_check(
    pull: Pull, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def busy(*a: object, **kw: object) -> object:
        raise RuntimeError("an agent works on the document")

    line = "Meridian did not raise the question: an agent works on the document"
    with monkeypatch.context() as patch, caplog.at_level(logging.WARNING):
        patch.setattr(pull.pay.service, "raise_items", busy)
        run = await pull.note(RAISED, TEST)
    [found] = await pull.pay.found()
    assert (run.verdict, found.state) == ("has_issues", "disputed")
    assert found.scenario.endswith(line)
    assert any("an agent works on the document" in r.getMessage() for r in caplog.records)
    assert (await pull.asked(), await pull.pay.results()) == ([], [["other_rule"]])

    await pull.note({"src/more.py": "x = 1\n"})
    [found] = await pull.pay.found()
    assert line not in found.scenario and len(await pull.asked()) == 1


async def test_a_scenario_that_the_owner_kept_gets_a_round(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    await pull.note(RAISED, TEST)
    await pull.answer("No, $500 is the limit.")
    pay.said = other_rule("keep")

    async def more(t: Turn) -> EngineTurn:
        """The round of the note, then the round of the finding."""
        again = "The owner answered: No, $500 is the limit." in t.prompt
        return await works(OLD if again else {"src/more.py": "x = 1\n"}, TEST)(t)

    await pull.round(more)
    assert "No, $500 is the limit." in pay.judged[-1].prompt
    [found] = await pay.found()
    assert (found.state, found.stage, found.detail["refused"]) == ("open", "pr", True)

    await pull.poll()
    run = await pull.poll()
    assert (run.verdict, run.rounds_post) == ("passes", 3)
    assert git(pay.remote, "show", f"{run.branch}:{PAY}") == "cap = 500"
    assert [f.state for f in await pay.found()] == ["fixed"]
    assert await pay.results() == [["other_rule"], ["other_rule"], ["held"]]
    assert len(await pull.asked()) == 1


async def test_a_note_can_name_the_answer_on_the_document(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    await pull.note(RAISED, TEST)
    await pull.answer("No, $500 is the limit.")
    prompts = []

    async def restores(t: Turn) -> EngineTurn:
        prompts.append(t.prompt)
        return await works(OLD, TEST)(t)

    run = await pull.round(restores, "Do what I answered on the document.")
    assert "Do what I answered on the document." in prompts[0]
    assert "Question: Which one is right, the scenario or the new test?" in prompts[0]
    assert "Answer: No, $500 is the limit." in prompts[0]
    assert [f.state for f in await pay.found()] == ["fixed"]
    assert git(pay.remote, "show", f"{run.branch}:{PAY}") == "cap = 500"


@pytest.mark.parametrize("corrected", [False, True])
async def test_a_round_gets_only_the_answers_about_the_text_in_force(
    pull: Pull, corrected: bool
) -> None:
    pay, low = pull.pay, pull.pay.ready.low[C2]  # noqa: F811
    await pull.note(RAISED, TEST)
    await pull.answer("No, $500 is the limit.")
    pay.said = other_rule("keep")
    if corrected:
        await edit(pay.service, pay.store, low, "integration-scenarios", 0, expected="$1000.")
        await ratify(pay.service, pay.store, low)
        pay.said = gives("proves")
    prompts = []

    async def more(t: Turn) -> EngineTurn:
        prompts.append(t.prompt)
        return await works({"src/more.py": "x = 1\n"}, TEST)(t)

    await pull.round(more)
    assert ("No, $500 is the limit." in prompts[0]) is not corrected


async def test_the_new_rule_waits_for_the_corrected_document(pull: Pull) -> None:
    pay, low = pull.pay, pull.pay.ready.low[C2]  # noqa: F811
    await pull.note(RAISED, TEST)
    await pull.answer("The new rule is right.")
    pay.said = other_rule("new_rule")
    run = await pull.note({"src/more.py": "x = 1\n"})
    title = (await pay.service.document(low)).title
    [found] = await pay.found()
    assert (run.verdict, run.rounds_post, found.state) == ("has_issues", 2, "disputed")
    assert "The owner answered: The new rule is right." in found.scenario
    assert found.scenario.endswith(
        f"The new rule is right, but the document has the old one. Correct"
        f' {(await pay.scenario(low))["id"]} in {title} and ratify it. Then press "Merge" on this'
        " work order."
    )
    assert len(await pull.asked()) == 1

    await edit(pay.service, pay.store, low, "integration-scenarios", 0, expected="$1000.")
    await ratify(pay.service, pay.store, low)
    pay.said = gives("proves")
    run = await pull.note({"src/most.py": "x = 1\n"})
    prompt = pay.judged[-1].prompt
    assert "expected: $1000." in prompt and "The answer of the owner" not in prompt
    assert [f.state for f in await pay.found()] == ["fixed"]
    assert (await pay.results())[-1] == ["proves"] and run.verdict == "passes"


async def test_a_lost_test_goes_into_the_next_round(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811

    def said(ask: Ask) -> Said:
        there = (ask.clone / NEW).exists()
        return (gives("proves", path=NEW) if there else gives("no_test"))(ask)

    pay.said = said
    await pull.round(works({TEST: "test_fee() {\n  true\n}\n", PAY: product(1000)}, TEST))
    assert [(f.state, f.stage) for f in await pay.found()] == [("open", "pr")]
    assert await pull.asked() == []
    pay.engine.scripts[W1] = works({NEW: cap_test(1000)}, TEST)
    await pull.poll()
    assert [f.state for f in await pay.found()] == ["fixed"]
    assert await pay.results() == [["no_test"], ["proves"]]


async def test_a_changed_rule_after_a_lost_test_waits_for_the_owner(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    pay.said = gives("no_test")
    await pull.round(works({TEST: "test_fee() {\n  true\n}\n", PAY: product(1000)}, TEST))
    pay.said = other_rule()
    pay.engine.scripts[W1] = works(RAISED, TEST)
    run = await pull.poll()
    assert (run.rounds_post, [f.state for f in await pay.found()]) == (2, ["disputed"])
    # and back: the finding is work for the coder again
    pay.said = gives("no_test")
    await pull.round(works({TEST: "test_fee() {\n  true\n}\n"}, TEST))
    assert await pay.results() == [["no_test"], ["other_rule"], ["no_test"]]
    assert [f.state for f in await pay.found()] == ["open"]


async def test_a_restored_test_that_the_product_does_not_pass_gets_a_round(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    await pull.note(RAISED, TEST)
    await pull.round(works({TEST: cap_test(500)}, TEST))
    [found] = await pay.found()
    assert (found.state, found.stage, found.detail["result"]) == ("open", "pr", "fails")
    pay.engine.scripts[W1] = works({PAY: product(500)})
    await pull.poll()
    run = await pull.poll()
    assert await pay.results() == [["other_rule"], ["fails"], ["held"]]
    assert (run.verdict, [f.state for f in await pay.found()]) == ("passes", ["fixed"])
    assert git(pay.remote, "show", f"{run.branch}:{PAY}") == "cap = 500"
    assert len(pay.judged) == 1


async def test_a_kept_scenario_from_before_the_pull_request_gets_a_round_after_it(
    pay: Shop,  # noqa: F811
    host: Host,  # noqa: F811
) -> None:
    """The loop before the pull request used all its rounds."""
    pay.said = other_rule()
    await pay.start(works(RAISED, TEST))
    await pay.reply("No, $500 is the limit.")
    pay.said = other_rule("keep")
    assert (await pay.again(works({}, TEST))).state == "pr_open"
    [found] = await pay.found()
    assert (found.state, found.stage) == ("open", "pre_pr")
    pull = Pull(pay, host)
    await pull.round(works({"src/more.py": "x = 1\n"}, TEST))
    assert [(f.state, f.stage) for f in await pay.found()] == [("open", "pr")]
    pay.engine.scripts[W1] = works(OLD, TEST)
    run = await pull.poll()
    assert [f.state for f in await pay.found()] == ["fixed"]
    assert git(pay.remote, "show", f"{run.branch}:{PAY}") == "cap = 500"


async def test_each_document_gets_its_question(pull: Pull) -> None:
    pay = pull.pay  # noqa: F811
    [web] = await pay.service.children_of(pay.ready.low[C3])
    await pay.linked(web.id, (await pay.scenario(pay.ready.low[C3]))["id"])
    await pull.note(RAISED, TEST)
    assert [f.state for f in await pay.found()] == ["disputed", "disputed"]
    assert (len(await pull.asked(C2)), len(await pull.asked(C3))) == (1, 1)


async def test_a_judge_with_no_answer_ends_the_round_with_no_push(pull: Pull) -> None:
    pay, before = pull.pay, await pull.pay.run()  # noqa: F811
    pay.said = gives("proves", path="tests/gone.py")
    run = await pull.round(works(RAISED, TEST))
    assert (run.state, run.head_sha) == ("pr_open", before.head_sha)
    assert pull.remote_head(run) == before.head_sha
    [failed] = [e for e in await pay.store.dev_events(run.id) if e.kind == "failed"]
    reason = str(failed.detail["reason"])
    assert reason.startswith("The check of the earlier tests gave no answer: ")
    assert (await pay.found(), await pay.results(), await pull.asked()) == ([], [], [])


async def test_the_app_tests_are_open_in_the_check(
    pull: Pull, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[bool] = []

    @asynccontextmanager
    async def app_tests(*a: object) -> AsyncIterator[None]:
        opened.append(True)
        yield
        opened.clear()

    def said(ask: Ask) -> Said:
        assert opened == [True]
        return other_rule()(ask)

    monkeypatch.setattr("meridian.application.development.prfix.app_tests_open", app_tests)
    pull.pay.said = said
    await pull.note(RAISED, TEST)
    assert await pull.pay.results() == [["other_rule"]]
