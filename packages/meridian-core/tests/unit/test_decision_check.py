"""The check of a change against the promoted decisions (MERIDIAN-223): what code does with the
agent's answer."""

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from binnacle_core import Decision
from test_development_review import _Engine, _row, _Runs

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.prompts import decision_check_system
from meridian.application.assistants.sources import SourceReads
from meridian.application.decisions.deferrals import Deferral
from meridian.application.decisions.links import LinkedDecision
from meridian.application.development.decisioncheck import (
    CheckAnswer,
    DecisionCheck,
    DecisionResult,
    Difference,
)
from meridian.application.development.ports import FindingRow, NewFinding
from meridian.application.development.reviewsession import ReviewFailed
from meridian.application.identity import operator

A, B = uuid4(), uuid4()
FILES = {"store.py": ["def save():", "    call()", "    call_again()"]}


def linked(id: UUID, outcome: str, supplemented_by: tuple[UUID, ...] = ()) -> LinkedDecision:
    decision = Decision(
        decision_id=id, domain="architecture", tier="long_term", status="current", scenario="s",
        outcome=outcome, reasoning="r", source="t",
        recorded_by=operator(), recorded_at=datetime.now(UTC),
    )  # fmt: skip
    return LinkedDecision(decision, supplemented_by, ())


def finding(decision: UUID = A, **kw: object) -> FindingRow:
    detail = {"decision_id": str(decision)}
    return _row(
        source="decision", path="store.py", line=2, scenario="NO RETRY", detail=detail, **kw
    )


def deferral(decision: UUID = A) -> Deferral:
    return Deferral(
        id=uuid4(), decision_id=decision, repo_id=uuid4(), module_id=None, path="store.py", line=2,
        quote="DEFERRED QUOTE", difference="ONE CALL", reason="A ONE-OFF", run_id=uuid4(),
        finding_id=uuid4(), tdd_id=uuid4(), work_order="WO-1", title="T", deferred_by="human:op",
        deferred_at=datetime.now(UTC), closed_at=None,
    )  # fmt: skip


def diff(same_as: object = None, line: int = 2, quote: str = "call()") -> dict[str, object]:
    return {
        "path": "store.py", "line": line, "quote": quote, "text": "it stops at a failure",
        "same_as": None if same_as is None else str(same_as),
    }  # fmt: skip


def res(id: UUID, result: str, *diffs: dict[str, object], **kw: object) -> dict[str, object]:
    base = {"decision_id": str(id), "result": result, "path": None, "line": None, "note": "n"}
    return {**base, "differences": list(diffs), **kw}


def answer(
    *results: dict[str, object], earlier: Sequence[dict[str, object]] = ()
) -> dict[str, object]:
    return {"results": list(results), "earlier": list(earlier)}


def verdict(f: FindingRow, said: str) -> dict[str, object]:
    return {"id": str(f.id), "verdict": said}


async def lines(found: Sequence[NewFinding]) -> dict[str, list[str]]:
    return {f.path: FILES[f.path] for f in found if f.path in FILES}


async def ask(
    tmp_path: Path,
    engine: _Engine,
    decisions: Sequence[LinkedDecision],
    earlier: Sequence[FindingRow] = (),
    deferrals: Sequence[Deferral] = (),
) -> CheckAnswer:
    check = DecisionCheck(
        engine,  # type: ignore[arg-type]
        "opus",
        SourceReads({"repo": (tmp_path, "abc123")}, {"repo": "https://example.com/r.git"}),
        brief="THE BRIEF",
        instructions="BASE RULES",
        limits=Limits(max_attempts=2),
        runs=lambda: _Runs(engine.log),
    )
    return await check.ask(decisions, "THE PACKAGE", earlier, deferrals, lines)


async def test_an_empty_list_opens_no_session(tmp_path: Path) -> None:
    engine = _Engine()
    assert await ask(tmp_path, engine, []) == CheckAnswer([], [], {})
    assert engine.opened == []


async def test_the_session_and_its_prompt(tmp_path: Path) -> None:
    f, d = finding(), deferral()
    results = [res(A, "not_touched"), res(B, "not_touched")]
    engine = _Engine({"results": results, "earlier": [verdict(f, "gone")]})
    await ask(tmp_path, engine, [linked(A, "RETRY", (B,)), linked(B, "NOT IMPORTS")], [f], [d])
    [opened] = engine.opened
    assert (opened["profile"], opened["verb"]) == ("opus", "code-review")
    assert opened["system_prompt"] == decision_check_system()
    assert [t.name for t in opened["tools"]] == ["list_files", "read_file", "search", "run"]  # type: ignore[attr-defined]
    assert engine.log == ["runs", "session"]
    prompt = engine.prompts[0]
    for part in ("THE BRIEF", "BASE RULES", "THE PACKAGE", "- repo@abc123", "RETRY", "NOT IMPORTS"):
        assert part in prompt
    assert f"supplemented by {B}" in prompt
    assert all(s in prompt for s in (str(f.id), "NO RETRY"))
    assert all(s in prompt for s in (str(d.id), "DEFERRED QUOTE", "ONE CALL", "A ONE-OFF"))


async def test_a_quote_of_one_line_corrects_the_line_of_a_difference(tmp_path: Path) -> None:
    engine = _Engine(answer(res(A, "not_obeyed", diff(line=9), diff(line=1, quote="call_again()"))))
    got = await ask(tmp_path, engine, [linked(A, "RETRY")])
    assert len(engine.prompts) == 1  # no retry
    assert [(d.line, d.quote) for d in got.differences] == [(2, "call()"), (3, "call_again()")]
    [result] = got.results
    assert (result.result, result.path, result.line) == ("not_obeyed", "store.py", 2)


async def test_a_complete_answer_takes_one_turn(tmp_path: Path) -> None:
    c = uuid4()
    engine = _Engine(
        answer(
            res(A, "obeyed", path="store.py", line=1),
            res(B, "not_obeyed", diff()),
            res(c, "not_touched"),
        )
    )
    got = await ask(tmp_path, engine, [linked(A, "a"), linked(B, "b"), linked(c, "c")])
    assert got.results == [
        DecisionResult(A, "obeyed", "store.py", 1, "n"),
        DecisionResult(B, "not_obeyed", "store.py", 2, "n"),
        DecisionResult(c, "not_touched", None, None, "n"),
    ]
    assert got.differences == [
        Difference(B, "store.py", 2, "call()", "it stops at a failure", None)
    ]
    assert len(engine.prompts) == 1


async def test_a_turn_with_no_output_is_tried_again_and_then_fails(tmp_path: Path) -> None:
    engine = _Engine(None, answer(res(A, "obeyed")))
    assert (await ask(tmp_path, engine, [linked(A, "a")])).results[0].result == "obeyed"
    with pytest.raises(ReviewFailed):
        await ask(tmp_path, _Engine(None, None), [linked(A, "a")])


BAD = res(A, "not_obeyed", diff(quote="other()"))


@pytest.mark.parametrize(
    ("first", "named"),
    [
        (answer(), "no result"),
        (answer(BAD), "the quote does not match store.py:2"),
        (
            answer(res(A, "not_obeyed", diff(line=9, quote="gone()"))),
            "store.py:9 is not a line at the head",
        ),
        (answer(res(A, "not_obeyed")), "`not_obeyed` with no difference"),
    ],
)
async def test_an_incomplete_answer_is_asked_for_once_more(
    tmp_path: Path, first: dict[str, object], named: str
) -> None:
    engine = _Engine(first, answer(res(A, "not_obeyed", diff())))
    got = await ask(tmp_path, engine, [linked(A, "a")])
    assert got.results[0].result == "not_obeyed" and len(got.differences) == 1
    assert len(engine.opened) == 1 and len(engine.prompts) == 2
    assert f"decision {A}: {named}" in engine.prompts[1]

    engine = _Engine(first, first)
    got = await ask(tmp_path, engine, [linked(A, "a")])
    assert [r.result for r in got.results] == ["not_checked"] and got.differences == []
    assert named in got.results[0].note
    assert len(engine.prompts) == 2


async def test_the_second_turn_changes_only_what_was_missing(tmp_path: Path) -> None:
    engine = _Engine(answer(res(A, "obeyed")), answer(res(A, "not_touched"), res(B, "obeyed")))
    got = await ask(tmp_path, engine, [linked(A, "a"), linked(B, "b")])
    assert [r.result for r in got.results] == ["obeyed", "obeyed"]
    assert str(B) in engine.prompts[1] and str(A) not in engine.prompts[1]


async def test_a_second_turn_with_no_output_keeps_the_first_answer(tmp_path: Path) -> None:
    engine = _Engine(answer(res(A, "obeyed")), None)
    got = await ask(tmp_path, engine, [linked(A, "a"), linked(B, "b")])
    assert [r.result for r in got.results] == ["obeyed", "not_checked"]
    assert len(engine.prompts) == 2


@pytest.mark.parametrize("again", [True, False])
async def test_a_checked_difference_stays_when_another_one_has_a_wrong_quote(
    tmp_path: Path, again: bool
) -> None:
    said = answer(res(A, "not_obeyed", diff(), diff(line=3, quote="other()")))
    got = await ask(tmp_path, _Engine(said, said if again else answer()), [linked(A, "a")])
    assert got.results[0].result == "not_obeyed"
    assert [d.line for d in got.differences] == [2]
    assert "the quote does not match store.py:3" in got.results[0].note


async def test_a_deferred_difference(tmp_path: Path) -> None:
    d = deferral()
    by_deferral = answer(res(A, "not_obeyed", diff(d.id)))
    got = await ask(tmp_path, _Engine(by_deferral), [linked(A, "a")], deferrals=[d])
    assert got.results == [DecisionResult(A, "deferred", "store.py", 2, "n")]
    assert got.differences[0].same_as == d.id

    # the finding that the deferral settled, in the same run
    f = finding(id=d.finding_id, state="deferred")
    by_finding = {**answer(res(A, "not_obeyed", diff(f.id))), "earlier": [verdict(f, "holds")]}
    got = await ask(tmp_path, _Engine(by_finding), [linked(A, "a")], [f], [d])
    assert got.results[0].result == "deferred"

    partly = answer(res(A, "not_obeyed", diff(d.id), diff(line=3, quote="call_again()")))
    got = await ask(tmp_path, _Engine(partly), [linked(A, "a")], deferrals=[d])
    assert got.results == [DecisionResult(A, "not_obeyed", "store.py", 3, "n")]
    assert [x.same_as for x in got.differences] == [d.id, None]


@pytest.mark.parametrize("kind", ["unknown", "no id", "of another decision"])
async def test_a_same_as_that_does_not_fit_is_none(tmp_path: Path, kind: str) -> None:
    other = deferral(B)
    same_as = {"unknown": uuid4(), "no id": "the first one", "of another decision": other.id}[kind]
    engine = _Engine(answer(res(A, "not_obeyed", diff(same_as)), res(B, "not_touched")))
    got = await ask(tmp_path, engine, [linked(A, "a"), linked(B, "b")], deferrals=[other])
    assert got.differences[0].same_as is None
    assert got.results[0].result == "not_obeyed"


async def test_each_earlier_finding_gets_a_verdict(tmp_path: Path) -> None:
    held, gone, silent = finding(), finding(B), finding(B)
    first = {
        "results": [res(A, "not_obeyed", diff(held.id)), res(B, "obeyed")],
        "earlier": [verdict(held, "holds"), verdict(gone, "gone"), {"id": "x", "verdict": "gone"}],
    }
    engine = _Engine(first, {"results": [], "earlier": []})
    got = await ask(tmp_path, engine, [linked(A, "a"), linked(B, "b")], [held, gone, silent])
    assert got.earlier == {held.id: "holds", gone.id: "gone", silent.id: "not_checked"}
    assert f"earlier finding {silent.id}: no verdict" in engine.prompts[1]
    assert str(gone.id) not in engine.prompts[1]

    engine = _Engine(first, {"results": [], "earlier": [verdict(silent, "gone")]})
    got = await ask(tmp_path, engine, [linked(A, "a"), linked(B, "b")], [held, gone, silent])
    assert got.earlier[silent.id] == "gone"


async def test_a_finding_that_a_difference_names_is_not_gone(tmp_path: Path) -> None:
    f = finding()
    said = {"results": [res(A, "not_obeyed", diff(f.id))], "earlier": [verdict(f, "gone")]}
    got = await ask(tmp_path, _Engine(said), [linked(A, "a")], [f])
    assert got.earlier == {f.id: "holds"}


async def test_a_decision_that_was_not_checked_closes_no_finding(tmp_path: Path) -> None:
    f = finding()
    said = {**answer(BAD), "earlier": [verdict(f, "gone")]}
    got = await ask(tmp_path, _Engine(said, said), [linked(A, "a")], [f])
    assert got.results[0].result == "not_checked"
    assert got.earlier == {f.id: "not_checked"}


async def test_an_id_stands_for_one_difference_only(tmp_path: Path) -> None:
    d = deferral()
    twice = answer(res(A, "not_obeyed", diff(d.id), diff(d.id, 3, "call_again()")))
    engine = _Engine(twice, twice)
    got = await ask(tmp_path, engine, [linked(A, "a")], deferrals=[d])
    assert f"{d.id} is the `same_as` of more than one difference" in engine.prompts[1]
    assert [(x.line, x.same_as) for x in got.differences] == [(2, d.id), (3, None)]
    assert (got.results[0].result, got.results[0].line) == ("not_obeyed", 3)


async def test_a_deferral_and_its_finding_are_one_id(tmp_path: Path) -> None:
    d = deferral()
    f = finding(id=d.finding_id, state="deferred")
    both = answer(
        res(A, "not_obeyed", diff(d.id), diff(f.id, 3, "call_again()")),
        earlier=[verdict(f, "holds")],
    )
    got = await ask(tmp_path, _Engine(both, both), [linked(A, "a")], [f], [d])
    assert [x.same_as for x in got.differences] == [d.id, None]


@pytest.mark.parametrize("result", ["obeyed", "not_touched"])
async def test_a_result_that_a_held_finding_contradicts_is_asked_again(
    tmp_path: Path, result: str
) -> None:
    f = finding()
    first = answer(res(A, result), earlier=[verdict(f, "holds")])
    engine = _Engine(first, first)
    got = await ask(tmp_path, engine, [linked(A, "a")], [f])
    assert f"`{result}`, but its earlier finding {f.id} is `holds`" in engine.prompts[1]
    assert (got.results[0].result, got.earlier) == ("not_checked", {f.id: "holds"})

    # the second turn can correct either side
    engine = _Engine(first, answer(earlier=[verdict(f, "gone")]))
    got = await ask(tmp_path, engine, [linked(A, "a")], [f])
    assert (got.results[0].result, got.earlier) == (result, {f.id: "gone"})
    engine = _Engine(first, answer(res(A, "not_obeyed", diff(f.id))))
    got = await ask(tmp_path, engine, [linked(A, "a")], [f])
    assert (got.results[0].result, got.earlier) == ("not_obeyed", {f.id: "holds"})


async def test_a_new_difference_of_the_second_turn_wins_over_the_first_result(
    tmp_path: Path,
) -> None:
    f = finding()
    first = answer(res(A, "obeyed"), earlier=[verdict(f, "holds")])
    second = answer(res(A, "not_obeyed", diff()), earlier=[verdict(f, "gone")])
    got = await ask(tmp_path, _Engine(first, second), [linked(A, "a")], [f])
    assert (got.results[0].result, len(got.differences)) == ("not_obeyed", 1)


async def test_a_late_verdict_can_contradict_a_result(tmp_path: Path) -> None:
    f = finding()
    engine = _Engine(answer(res(A, "obeyed")), answer(earlier=[verdict(f, "holds")]))
    got = await ask(tmp_path, engine, [linked(A, "a")], [f])
    assert (got.results[0].result, got.earlier) == ("not_checked", {f.id: "holds"})


async def test_two_incomplete_turns_are_joined_by_place(tmp_path: Path) -> None:
    first = answer(res(A, "not_obeyed", diff(), diff(line=9, quote="gone()")))
    second = answer(
        res(A, "not_obeyed", diff(line=3, quote="call_again()"), diff(line=9, quote="gone()"))
    )
    got = await ask(tmp_path, _Engine(first, second), [linked(A, "a")])
    assert sorted(d.line for d in got.differences) == [2, 3]
    got = await ask(tmp_path, _Engine(first, first), [linked(A, "a")])
    assert [d.line for d in got.differences] == [2]


async def test_a_second_verdict_counts_only_where_the_retry_asked(tmp_path: Path) -> None:
    f = finding()
    first = answer(res(A, "not_obeyed", diff()), earlier=[verdict(f, "holds")])
    second = answer(res(B, "obeyed"), earlier=[verdict(f, "gone")])
    got = await ask(tmp_path, _Engine(first, second), [linked(A, "a"), linked(B, "b")], [f])
    assert got.earlier == {f.id: "holds"}


async def test_an_accepted_dispute_counts_as_obeyed(tmp_path: Path) -> None:
    f, d = finding(state="dispute_accepted"), deferral()
    held = [verdict(f, "holds")]
    only = answer(res(A, "not_obeyed", diff(f.id)), earlier=held)
    got = await ask(tmp_path, _Engine(only), [linked(A, "a")], [f], [d])
    assert got.results == [DecisionResult(A, "obeyed", "store.py", 2, "n")]

    again = diff(d.id, 3, "call_again()")
    mixed = answer(res(A, "not_obeyed", diff(f.id), again), earlier=held)
    got = await ask(tmp_path, _Engine(mixed), [linked(A, "a")], [f], [d])
    assert got.results == [DecisionResult(A, "deferred", "store.py", 3, "n")]

    new = answer(res(A, "not_obeyed", diff(f.id), diff(None, 3, "call_again()")), earlier=held)
    got = await ask(tmp_path, _Engine(new), [linked(A, "a")], [f], [d])
    assert got.results[0].result == "not_obeyed"


def test_the_prompt_says_the_rules_that_code_checks() -> None:
    text = " ".join(decision_check_system().split())
    assert "Use each id for one difference only" in text
    assert "with its id in `same_as`, or the id of the deferral, when one fits" in text
    assert "the agent" not in text.lower()
