"""The checks of an appraisal's answer and its prompt (MERIDIAN-256): one session, no tools, one
repair turn."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from test_pin_propose import Engine, ok

from meridian.application.assistants.appraisal import Appraiser, Group, RaisedItem
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.docmodel import load_declaration
from meridian.application.ports import AppraisalStore, ThreadMessageRow, ThreadRow

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
TEXT = (
    "<!-- mdid:b1 -->\n# Library\n\n<!-- mdid:b2 -->\nA **late** book gets `one` reminder.\n\n"
    "<!-- mdid:b3 -->\n- id: GOAL-1; outcome: Fewer late returns; success_metric: 5%"
)


def item(note: str = "Which day?", *replies: tuple[str, str], **over: Any) -> RaisedItem:
    thread = ThreadRow(**{
        "id": uuid4(), "document_id": uuid4(), "block_id": "b2", "kind": "finding",
        "severity": "blocking", "class_": "missing", "raised_against": None, "state": "rejected",
        "state_reason": "Not now.", "raised_on_proposal": None, "raised_on_revision": uuid4(),
        "decided_on_revision": None, "anchor_meta": None, "created_at": NOW, "reopened_at": None,
        "reopened_reason": None, "session_id": "secret-session", **over,
    })  # fmt: skip
    said = [("agent:meridian", note), *replies]
    messages = tuple(ThreadMessageRow(uuid4(), thread.id, body, who, NOW) for who, body in said)
    return RaisedItem(thread, messages, "frd")


def group(*items: RaisedItem, **over: Any) -> Group:
    return Group(**{
        "document_id": uuid4(), "doc_type": "frd", "view": "raised", "run_id": uuid4(),
        "text": TEXT, "parents": (("prd", "The product lends books."),), "items": items, **over,
    })  # fmt: skip


def one(n: int = 1, **over: object) -> dict[str, object]:
    return {
        "n": n, "topic": "The day of the reminder", "reason": "No text says it.", "quote": "",
        "need": "decision", "document": "frd", "form": "good", "sure": True, **over,
    }  # fmt: skip


def answer(*items: dict[str, object], **over: object) -> EngineTurn:
    return ok({"items": list(items), "not_asked": [], "later_text": [], **over})


def ask(**over: object) -> dict[str, object]:
    return {"question": "For how long?", "why": "It is open.", "quote": "one reminder",
            "items": [1], **over}  # fmt: skip


def appraiser(engine: Engine, **settings: Any) -> Appraiser:
    """`judge` reads no document and no store."""
    nothing = cast(Any, None)
    return Appraiser(
        nothing, cast(AppraisalStore, nothing), cast(Any, engine), load_declaration(),
        RunnerSettings(**settings),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("bad", "told"),
    [
        (answer(one(1)), "item 2 has no answer"),
        (answer(one(1), one(1), one(2)), "item 1 has 2 answers"),
        (answer(one(1), one(2), one(3)), "there is no item 3"),
        (answer(one(1), one(2, quote="A late book gets two reminders.")), "gets two reminders"),
        (answer(one(1), one(2), not_asked=[ask(items=[1, 7])]), "there is no item 7"),
        (answer(one(1), one(2), not_asked=[ask(quote="")]), "needs a quote"),
        (answer(one(1), one(2), not_asked=[ask(quote="No such text")]), "No such text"),
        (
            answer(one(1), one(2), later_text=[{"quote": "", "document": "tdd", "why": "Tool."}]),
            "needs a quote",
        ),
        (answer(one(1), one(2, need="maybe")), "'maybe'"),
        (answer(one(1), one(2, document="blueprint")), "'blueprint'"),
        (ok({"items": [{"n": 1}, {"n": 2}], "not_asked": [], "later_text": []}), "malformed"),
    ],
)
async def test_a_bad_answer_gives_a_repair_turn_that_names_the_problem(
    bad: EngineTurn, told: str
) -> None:
    engine = Engine([bad, answer(one(1), one(2))])
    rows = await appraiser(engine).judge(group(item(), item()))
    assert [r.view for r in rows] == ["raised", "raised", "round"]
    assert engine.session is not None and engine.session.closed
    _, repair = engine.session.prompts
    assert told in repair

    twice = Engine([bad, bad, answer(one(1), one(2))])
    with pytest.raises(ValueError, match="answer|item|quote|malformed|maybe|blueprint"):
        await appraiser(twice).judge(group(item(), item()))
    assert twice.session is not None and twice.session.closed
    assert len(twice.session.prompts) == 2


async def test_the_error_of_a_bad_answer_has_no_text_of_the_document() -> None:
    """It goes to the log. The repair prompt has the words."""
    bad = answer(one(1, quote="Clerks lose the blue form."), one(2, need="Clerks"))
    engine = Engine([bad, bad])
    with pytest.raises(ValueError) as failed:
        await appraiser(engine).judge(group(item(), item()))
    said = str(failed.value)
    assert "item 1: the quote is in no text" in said and "item 2: " in said and "`need`" in said
    assert "Clerks" not in said
    assert engine.session is not None
    assert "Clerks lose the blue form." in engine.session.prompts[1]


@pytest.mark.parametrize(
    "quote",
    [
        "A late book gets one reminder.",  # no emphasis and no code marks
        "outcome: Fewer late returns; success_metric: 5%",
        "The product lends books.",  # a parent
        "Which day?",  # an item
        "Not now.",  # its reason
        "On Monday.",  # a reply
    ],
)
async def test_a_quote_comes_from_each_text_that_the_agent_got(quote: str) -> None:
    engine = Engine([answer(one(quote=quote))])
    [row, _] = await appraiser(engine).judge(
        group(item("Which day?", ("human:owner", "On Monday.")))
    )
    assert row.quote == quote


async def test_a_turn_with_no_output_gets_the_prompt_again() -> None:
    failed = EngineTurn(ok=False, structured_output=None, reason="no JSON", usage={})
    engine = Engine([failed, answer(one())])
    await appraiser(engine).judge(group(item()))
    assert engine.session is not None
    first, second = engine.session.prompts
    assert "no JSON" in second and first in second

    lost = EngineTurn(ok=False, structured_output=None, reason="refused", usage={},
                      session_lost=True)  # fmt: skip
    engine = Engine([lost, answer(one())])
    with pytest.raises(ValueError, match="refused"):
        await appraiser(engine).judge(group(item()))


async def test_the_rows_of_a_round() -> None:
    first, second = item(), item()
    later = {"quote": "`one` reminder", "document": "tdd", "why": "It is a tool."}
    engine = Engine([answer(one(2, sure=False, form="no-options"), one(1),
                            not_asked=[ask(items=[2])], later_text=[later])])  # fmt: skip
    judged = group(first, second)
    a, b, whole, asked, text = await appraiser(engine).judge(judged)
    assert (a.thread_id, a.need, a.document, a.form, a.sure) == (
        first.thread.id, "decision", "frd", "good", True
    )  # fmt: skip
    assert (b.thread_id, b.form, b.sure) == (second.thread.id, "no-options", False)
    assert (whole.view, whole.topic, whole.reason, whole.quote) == ("round", "", "", "")
    assert (asked.view, asked.topic, asked.reason) == ("not-asked", "For how long?", "It is open.")
    assert asked.threads == (second.thread.id,)
    assert (text.view, text.topic, text.reason, text.document) == (
        "later-text", "", "It is a tool.", "tdd"
    )  # fmt: skip
    rows = (a, b, whole, asked, text)
    assert {r.run_id for r in rows} == {judged.run_id}
    assert {r.document_id for r in rows} == {judged.document_id}
    assert len({r.session_id for r in rows}) == 1
    assert [r.created_at for r in rows] == sorted({r.created_at for r in rows})


async def test_items_with_no_review_have_no_round() -> None:
    engine = Engine([answer(one(), not_asked=[ask(quote="nowhere", items=[9])])])
    [row] = await appraiser(engine).judge(group(item(), run_id=None))
    assert (row.view, row.run_id) == ("raised", None)
    assert engine.session is not None
    assert "give empty lists in `not_asked` and `later_text`" in engine.session.prompts[0]


async def test_a_problem_that_somebody_else_found_is_missed_or_not() -> None:
    given = {k: v for k, v in one().items() if k not in ("need", "document", "form")}
    engine = Engine([ok({"items": [{**given, "missed": "came-later"}]})])
    [row] = await appraiser(engine).judge(group(item(), view="missed"))
    assert (row.view, row.missed, row.need, row.document, row.form) == (
        "missed", "came-later", None, None, None
    )  # fmt: skip
    [opened] = engine.opened
    assert "`came-later`" in opened["system"] and set(opened["schema"]["properties"]) == {"items"}
    assert engine.session is not None and "give empty lists" not in engine.session.prompts[0]


async def test_the_prompt_has_its_parts_in_order_and_no_session_id() -> None:
    engine = Engine([answer(one())])
    judged = group(item("Which $day?", ("human:somebody", "Monday.")))
    await appraiser(engine).judge(judged)
    [opened] = engine.opened
    assert (opened["verb"], opened["tools"]) == ("appraise", ())
    assert engine.session is not None
    [prompt] = engine.session.prompts
    parts = [
        "- `prd` (Product Requirements Document) owns: promises to the user",
        "Next: the writer of the FRD.",
        "Review criteria:",
        "The product lends books.",
        "# The document with the items: frd",
        "A **late** book",
        '"class": "missing"',
        '"raised_on": "frd"',
        "Which $day?",
        "Monday.",
        '"state": "rejected"',
        "Not now.",
    ]
    found = [prompt.index(p) for p in parts]
    assert found == sorted(found)
    assert "secret-session" not in prompt and "somebody" not in prompt


@pytest.mark.parametrize(("less", "kept"), [(1, "frd"), (1_100, None)])
async def test_over_the_budget_the_parents_go_the_top_one_first(
    less: int, kept: str | None
) -> None:
    parents = (("prd", "P" * 1000), ("frd", "F" * 1000))
    judged = group(item(), doc_type="tdd", parents=parents)
    engine = Engine([answer(one())])
    await appraiser(engine, prompt_chars=None).judge(judged)
    assert engine.session is not None
    [whole] = engine.session.prompts

    # a quote of a parent that was left out is not in the texts that the agent got
    engine = Engine([answer(one(quote="P" * 20)), answer(one())])
    await appraiser(engine, prompt_chars=len(whole) - less).judge(judged)
    assert engine.session is not None
    prompt, repair = engine.session.prompts
    assert "P" * 1000 not in prompt and TEXT in prompt
    assert ("F" * 1000 in prompt) == (kept == "frd")
    assert "P" * 20 in repair


async def test_over_the_budget_the_oldest_earlier_items_go_first() -> None:
    old, new = item("O" * 500), item("N" * 500)
    judged = group(item(), earlier=(old, new))
    engine = Engine([answer(one())])
    await appraiser(engine, prompt_chars=None).judge(judged)
    assert engine.session is not None
    [whole] = engine.session.prompts
    assert whole.index("O" * 500) < whole.index("N" * 500) < whole.index("Which day?")
    assert "secret-session" not in whole

    # a quote of an item that was left out is not in the texts that the agent got
    engine = Engine([answer(one(quote="O" * 20)), answer(one(quote="N" * 20))])
    await appraiser(engine, prompt_chars=len(whole) - 100).judge(judged)
    assert engine.session is not None
    prompt, repair = engine.session.prompts
    assert "O" * 500 not in prompt and "Left out: the 1 oldest" in prompt
    assert "N" * 500 in prompt and TEXT in prompt and "The product lends books." in prompt
    assert "O" * 20 in repair


async def test_the_time_limit_is_the_one_of_the_verb() -> None:
    engine = Engine(["hang"])
    limits = {"appraise": Limits(time_cap_seconds=0.05)}
    with pytest.raises(ValueError, match=r"longer than 0\.05 s"):
        await asyncio.wait_for(appraiser(engine, limits=limits).judge(group(item())), 5)
    assert engine.session is not None and engine.session.closed


async def test_a_close_that_fails_does_not_lose_the_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = Engine([answer(one())])
    opening: Callable[..., Any] = engine.open_session

    async def open_session(**given: Any) -> Any:
        session = await opening(**given)

        async def close() -> None:
            raise RuntimeError("the process is gone")

        session.close = close
        return session

    engine.open_session = open_session  # type: ignore[method-assign]
    assert len(await appraiser(engine).judge(group(item()))) == 2
    assert "did not close" in caplog.text
