"""The session that finds surprising examples in an FRD (MERIDIAN-295): what it reads, the
checks of its output, and that a failure gives no examples and never an error."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_draft_runner import FakeEngine
from test_revise_runner import turn
from test_tdd_ratify import add, chain

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import examples as examples_module
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.examples import find_examples
from meridian.application.assistants.passes import _Passes
from meridian.application.assistants.prompts import open_prompt_record
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring import service as service_module
from meridian.application.authoring.content import checks, save_findings
from meridian.application.authoring.examples import EXAMPLE_CLASS, Example, read_of
from meridian.application.docmodel import load_declaration
from meridian.application.ports import RevisionRow, RunRow, ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding

DECL = load_declaration()
FEE = "The system charges a fee for each calendar day that a book is late."
QUOTE = "a fee for each calendar day"
#: `chain` makes the first two requirements, "It does 1." and "It does 2."
ONE, TWO, LATE = "REQ-ACME-001", "REQ-ACME-002", "REQ-ACME-003"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


@dataclass
class Frd:
    service: AuthoringService
    run: RunRow
    stored: StoredContent
    ancestors: dict[str, StoredContent]


@pytest.fixture
async def frd(service: AuthoringService, meridian_store: MeridianStore) -> Frd:
    """An FRD with the rule of the late fee and one criterion on it, in a review run."""
    _, doc_id, _ = await chain(service, meridian_store)
    await add(service, meridian_store, doc_id, "functional-requirements",
              {"label": "R1", "statement": FEE, "feature": "FEAT-ACME-01"})  # fmt: skip
    for n in range(4, 8):  # more requirements, for a list of more than five examples
        await add(service, meridian_store, doc_id, "functional-requirements",
                  {"label": "R1", "statement": f"It does {n}.", "feature": "FEAT-ACME-01"})  # fmt: skip
    await add(service, meridian_store, doc_id, "acceptance-criteria",
              {"requirement": LATE, "criterion": {"shape": "invariant", "always": "it is late"}})  # fmt: skip
    row = await meridian_store.latest_revision(doc_id)
    assert row is not None
    run = await service.start_run(doc_id, "review", row.id)
    stored = StoredContent.model_validate(row.content)
    return Frd(service, run, stored, await service.ancestors(doc_id))


def case(requirement: str = LATE, quote: str = QUOTE, **parts: str) -> dict[str, str]:
    return {
        "requirement": requirement,
        "quote": quote,
        "given": "a book that is due on Monday",
        "when": "the reader returns it on Tuesday at 00:01",
        "then": "the fee is one full day",
        "why": "One minute costs the same as a full day.",
        "proposal": "Add a grace period of one hour.",
        **parts,
    }


def example(frd: Frd, **given: str) -> Example:
    entry = case(**given)
    return Example(**entry, read=read_of(frd.stored, entry["requirement"], DECL.normalization))


def thread(frd: Frd, state: str, reason: str | None, **given: str) -> ThreadRow:
    """The item of an earlier example, with the state and the reason of its close."""
    return ThreadRow(
        uuid4(), frd.run.document_id, "b", "question", "blocking", EXAMPLE_CLASS, None, state,
        reason, None, None, None, None, datetime.now(UTC), None, None,
        example=example(frd, **given).as_json(),
    )  # fmt: skip


def output(*examples: dict[str, str], usage: dict[str, object] | None = None) -> EngineTurn:
    return turn({"examples": list(examples)}, usage)


async def find(
    frd: Frd,
    *script: Any,
    requirements: Sequence[str] = (ONE, TWO, LATE),
    items: Sequence[dict[str, object]] = (),
    earlier: Sequence[ThreadRow] = (),
    deadline: float | None = None,
) -> tuple[list[Example], dict[str, Any], FakeEngine]:
    fake = FakeEngine(list(script))
    passes = _Passes(frd.service, DECL, fake, RunnerSettings())
    found, usage = await find_examples(
        passes, frd.run, frd.stored, frd.ancestors, requirements, items, earlier, deadline
    )
    return found, usage, fake


async def test_a_good_output_gives_the_examples_with_what_they_read(frd: Frd):
    record = open_prompt_record()
    found, usage, fake = await find(
        frd, output(case(), case(ONE, "It does 1."), usage={"input_tokens": 5})
    )

    assert found == [example(frd), example(frd, requirement=ONE, quote="It does 1.")]
    assert len(found[0].read) == 2  # the requirement and its criterion
    assert usage == {
        "requirements": 3, "examples": 2, "dropped": [], "tokens": {"input_tokens": 5}, "state": "ok",
    }  # fmt: skip
    [(_, system, _, session)] = fake.sessions
    assert fake.verbs == ["examples"] and len(session.prompts) == 1 and session.closed
    assert "I did not want that" in system
    assert [t.name for t in session.tools] == ["read_items"]
    assert set(record) == {"ste.md", "examples-system.md", "examples.md"}


async def test_no_example_is_a_good_output(frd: Frd):
    found, usage, fake = await find(frd, output())

    assert (found, usage["state"], usage["examples"]) == ([], "ok", 0)
    assert len(fake.sessions[0][3].prompts) == 1


async def test_a_quote_of_the_prd_is_good(frd: Frd):
    found, _, _ = await find(frd, output(case(quote="No lost orders")))

    assert [e.quote for e in found] == ["No lost orders"]


async def test_the_first_prompt_has_the_document_and_what_not_to_repeat(frd: Frd):
    reason = "No reader can have two cards."
    earlier = [thread(frd, "rejected", reason, requirement=TWO, given="a reader with two cards")]
    note = "The fee has no currency."
    items = [{"section": "functional-requirements", "item": LATE, "note": note}]
    _, _, fake = await find(frd, output(), requirements=(ONE, LATE), items=items, earlier=earlier)

    prompt = fake.sessions[0][3].prompts[0]
    lead, listed = prompt.split("# The requirements to examine")
    listed, rest = listed.split("# The review's items")
    assert FEE in lead and "GOAL-ACME-001" in lead  # the FRD, and the items of its parent
    assert ONE in listed and LATE in listed and TWO not in listed
    assert note in rest
    assert "a reader with two cards" in rest and '"state": "rejected"' in rest
    assert reason in rest  # the owner's words say which kind of case is of no use


BAD = {
    "another requirement": (case("REQ-ACME-099"), "REQ-ACME-099 is not in the list"),
    "a requirement not to examine": (case("REQ-ACME-004"), "REQ-ACME-004 is not in the list"),
    "no such quote": (case(quote="a fee for each hour"), "'a fee for each hour' is not in the"),
    "a blank text": (case(why="  "), "why is empty"),
    "a control character": (case(proposal="One\x07 hour."), "proposal contains a control"),
    "a line break": (case(given="a book\na reader"), "one line"),
    "a text the save refuses": (case(then="REQ-ACME-099 gives the fee"), "REQ-ACME-099"),
}


@pytest.mark.parametrize(("bad", "line"), BAD.values(), ids=BAD.keys())
async def test_a_bad_example_is_repaired(frd: Frd, bad: dict[str, str], line: str):
    first = output(case(ONE, "It does 1."), bad)
    found, usage, fake = await find(frd, first, output(case()))

    repair = fake.sessions[0][3].prompts[1]
    assert "example 2" in repair and line in repair and "example 1" not in repair
    assert found == [example(frd)]
    assert usage["state"] == "ok" and usage["dropped"] == []


@pytest.mark.parametrize(("bad", "line"), BAD.values(), ids=BAD.keys())
async def test_an_example_that_is_still_bad_is_dropped_alone(
    frd: Frd, bad: dict[str, str], line: str
):
    given = output(bad, case(ONE, "It does 1."))
    found, usage, _ = await find(frd, given, given)

    assert [e.requirement for e in found] == [ONE]
    assert usage["state"] == "ok" and usage["examples"] == 1
    [dropped] = usage["dropped"]
    assert dropped["n"] == 1 and any(line in p for p in dropped["problems"])


async def test_a_second_example_of_a_requirement_is_repaired_and_then_dropped(frd: Frd):
    given = output(case(), case(when="the reader returns it on Sunday"))
    found, usage, fake = await find(frd, given, given)

    assert "example 2" in fake.sessions[0][3].prompts[1]
    assert found == [example(frd)]
    assert usage["dropped"] == [
        {"n": 2, "problems": [f"{LATE} has an example already; give one for a requirement"]}
    ]


async def test_the_second_example_of_a_requirement_stays_when_the_first_is_bad(frd: Frd):
    given = output(case(quote="no such words"), case())
    found, usage, _ = await find(frd, given, given)

    assert found == [example(frd)] and [d["n"] for d in usage["dropped"]] == [1]


async def test_of_more_than_five_the_first_five_stay(frd: Frd):
    ids = [f"REQ-ACME-00{n}" for n in range(1, 8)]
    six = output(*(case(i) for i in ids[:6]))
    found, usage, fake = await find(frd, six, six, requirements=ids)

    assert "more than 5" in fake.sessions[0][3].prompts[1]
    assert [e.requirement for e in found] == ids[:5]
    assert [d["n"] for d in usage["dropped"]] == [6]


async def test_a_turn_with_no_output_twice_is_a_failed_session(frd: Frd):
    found, usage, fake = await find(frd, turn(None), turn(None))

    assert found == [] and usage["state"] == "failed" and usage["reason"]
    assert (usage["requirements"], usage["examples"]) == (3, 0)
    assert len(fake.sessions[0][3].prompts) == 2


async def test_a_repair_turn_with_no_output_keeps_the_good_examples(frd: Frd):
    first = output(case(), case(ONE, "no such words"))
    found, usage, _ = await find(frd, first, turn(None))

    assert found == [example(frd)] and usage["state"] == "ok"
    assert [d["n"] for d in usage["dropped"]] == [2]


async def test_a_time_out_is_a_failed_session(frd: Frd, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(examples_module, "_EXAMPLE_SECONDS", 0.05)

    async def hang(session: Any) -> EngineTurn:
        await asyncio.sleep(5)
        return output(case())

    found, usage, fake = await find(frd, hang)

    assert found == [] and usage["state"] == "failed"
    assert "time cap of 0.05 seconds" in usage["reason"] and fake.sessions[0][3].closed


async def test_the_session_leaves_the_rating_pass_its_time(frd: Frd):
    left = asyncio.get_running_loop().time() + 100
    found, usage, fake = await find(frd, deadline=left)

    assert found == [] and usage["state"] == "failed" and fake.sessions == []
    assert "seconds left of the run's time cap" in usage["reason"]


async def test_an_engine_error_is_a_failed_session(frd: Frd):
    found, usage, _ = await find(frd, RuntimeError("socket"))

    assert found == [] and usage["state"] == "failed" and "socket" in usage["reason"]


async def test_an_error_before_the_session_is_a_failed_session(
    frd: Frd, monkeypatch: pytest.MonkeyPatch
):
    async def down(document_id: UUID) -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(frd.service, "document_view", down)
    found, usage, _ = await find(frd)

    assert found == [] and usage["state"] == "failed" and "no database" in usage["reason"]


async def test_the_tokens_of_both_turns_are_counted(frd: Frd):
    bad = output(case(quote="no such words"), usage={"input_tokens": 5})
    _, usage, _ = await find(frd, bad, output(case(), usage={"input_tokens": 7}))

    assert usage["tokens"] == {"input_tokens": 12}


async def test_a_failure_that_the_frd_has_already_does_not_drop_an_example(
    frd: Frd, monkeypatch: pytest.MonkeyPatch
):
    """The save refuses new failures only, and so does the check."""
    read = service_module.current
    had: list[DocFinding] = []

    def broken(decl: Declaration, stored: StoredContent, latest: RevisionRow) -> StoredContent:
        content = read(decl, stored, latest)
        first, *others = content.structured["functional-requirements"]
        lost = ({**first, "feature": "FEAT-ACME-77"}, *others)
        content = content.model_copy(
            update={"structured": {**content.structured, "functional-requirements": lost}}
        )
        had.extend(save_findings(checks(decl, content.as_document_content(), frd.ancestors)))
        return content

    monkeypatch.setattr(service_module, "current", broken)
    found, usage, fake = await find(frd, output(case()))

    assert any("FEAT-ACME-77" in f.message for f in had)
    assert found == [example(frd)] and usage["dropped"] == []
    assert len(fake.sessions[0][3].prompts) == 1


async def test_a_slow_check_stops_at_the_time_cap(frd: Frd, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(examples_module, "_EXAMPLE_SECONDS", 0.3)
    real = frd.service.suggestion_findings
    calls: list[str] = []

    async def slow(*args: Any) -> list[DocFinding]:
        calls.append("start")
        if len(calls) == 1:  # the check in the session; the last one is after it
            await asyncio.sleep(3)
            calls.append("end of the slow check")
        return await real(*args)

    monkeypatch.setattr(frd.service, "suggestion_findings", slow)
    found, _, fake = await find(frd, output(case()))

    assert calls == ["start", "start"] and fake.sessions[0][3].closed
    assert found == [example(frd)]
