"""What happens when the owner answers a surprising example (MERIDIAN-295, parts 4 to 6)."""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from contextvars import Context
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder
from test_frd import accept_all, change, extract, latest, prd, reviewed

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import (
    AuthoringService,
    BlockEdit,
    ChecksFailed,
    RatificationRefused,
    can_defer,
)
from meridian.application.authoring.examples import EXAMPLE_CLASS, Example, note_of, read_of
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import NewThread, NewThreadMessage, ThreadRow
from meridian.application.request_cache import request_cache

DECL = load_declaration()
FEE, LEND = "REQ-ACME-001", "REQ-ACME-002"
STATEMENTS = {
    FEE: "The system charges a fee for each calendar day that a book is late.",
    LEND: "The system lends a book to one reader.",
}
OPEN = "1 blocking item open"
SUGGESTION_WAITS = r"^Accept or reject the waiting suggestion for this example first\.$"
OUT_OF_DATE = r"^The text changed after this example\. Press Review\.$"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


@dataclass
class Case:
    service: AuthoringService
    store: MeridianStore
    frd: UUID

    async def item(self, section: str, item_id: str) -> dict[str, Any]:
        items = (await latest(self.store, self.frd)).structured[section]
        return dict(next(i for i in items if i["id"] == item_id))

    async def example(self, requirement: str = FEE, **parts: str) -> UUID:
        """An open example on `requirement`, stored as a review stores it."""
        stored = await latest(self.store, self.frd)
        row = await self.store.latest_revision(self.frd)
        assert row is not None
        example = replace(
            Example(
                requirement=requirement,
                quote=STATEMENTS[requirement],
                given="a book that is due on Monday",
                when="the reader returns it on Tuesday at 00:01",
                then="the fee is one full day",
                why="One minute costs the same as a full day.",
                proposal="Add a grace period of one hour.",
                read=read_of(stored, requirement, DECL.normalization),
            ),
            **parts,  # type: ignore[arg-type]
        )
        block = str((await self.item("functional-requirements", requirement))["block_id"])
        thread = NewThread(
            uuid4(), self.frd, block, "question", "blocking", EXAMPLE_CLASS,
            raised_on_revision=row.id, example=example.as_json(),
        )  # fmt: skip
        note = NewThreadMessage(uuid4(), thread.id, note_of(example), agent().as_str())
        await self.store.insert_threads([thread], [note])
        return thread.id

    async def state(self, thread_id: UUID) -> tuple[str, str | None]:
        thread = await self.thread(thread_id)
        return thread.state, thread.state_reason

    async def thread(self, thread_id: UUID) -> ThreadRow:
        return await self.service.thread(thread_id)

    async def seq(self) -> int:
        row = await self.store.latest_revision(self.frd)
        assert row is not None
        return row.seq

    async def criteria(self) -> list[str]:
        items = (await latest(self.store, self.frd)).structured["acceptance-criteria"]
        return [str(i["id"]) for i in items]

    async def requests(self) -> list[str]:
        """The reasons of the open review requests."""
        rows = await self.service.review_requests(self.frd)
        return [r.reason for r in rows if r.completed_at is None]

    async def suggest(self, changes: Sequence[Mapping[str, object]], item: UUID | None) -> UUID:
        """A waiting suggestion of a finished answer run on `item`."""
        base = await self.store.latest_revision(self.frd)
        assert base is not None
        run = await self.service.start_run(self.frd, "revise", base.id, item)
        await self.service.submit_suggestions(
            self.frd, [("Per the answer.", list(changes))], [], agent(),
            run_id=run.id, attempts=1, usage=None,
        )  # fmt: skip
        [view] = [v for v in await self.service.suggestions(self.frd) if v.row.state == "waiting"]
        return view.row.id

    async def new_rule(self, requirement: str = FEE) -> list[dict[str, object]]:
        """A changed statement, and the case with its new result."""
        now = await self.item("functional-requirements", requirement)
        fields = {k: v for k, v in now.items() if k not in ("id", "block_id", "authored_by")}
        item = {"label": requirement, **fields, "statement": "A late book has one free hour."}
        return [
            {"section": "functional-requirements", "action": "replace",
             "block_id": now["block_id"], "after": None, "item": item},
            criterion(requirement, "the fee is zero"),
        ]  # fmt: skip

    async def edit(self, requirement: str) -> None:
        """The owner changes the statement of `requirement` by hand."""
        now = await self.item("functional-requirements", requirement)
        fields = {k: v for k, v in now.items() if k not in ("id", "block_id", "authored_by")}
        await self.service.save(
            self.frd, base_seq=await self.seq(), proposal_id=None, actor=operator(),
            edits=[BlockEdit(block_id=str(now["block_id"]),
                             fields={**fields, "statement": "Another rule."})],
        )  # fmt: skip


def criterion(requirement: str, then: str) -> dict[str, object]:
    shape = {"shape": "behavioural", "given": "a late book", "when": "it comes back", "then": then}
    return change("acceptance-criteria", {"requirement": requirement, "criterion": shape})


@pytest.fixture
async def case(service: AuthoringService, meridian_store: MeridianStore) -> Case:
    """An FRD that can be ratified: two requirements, the first with two criteria."""
    frd = await extract(service, meridian_store, await prd(service))
    await accept_all(service, frd.id)
    base = await meridian_store.latest_revision(frd.id)
    assert base is not None
    run = await service.start_run(frd.id, "detail", base.id)
    changes = [
        change("functional-requirements",
               {"label": f"R{n}", "statement": text, "feature": f"FEAT-ACME-0{n}"})
        for n, text in enumerate(STATEMENTS.values(), 1)
    ] + [criterion("R1", "there is a fee"), criterion("R1", "there is a bill"),
         criterion("R2", "it is free")]  # fmt: skip
    await service.submit_suggestions(
        frd.id, [("Details.", changes)], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, frd.id)
    await reviewed(service, frd.id)
    assert (await service.gate(frd.id)).reasons == ()
    return Case(service, meridian_store, frd.id)


async def ratify(case: Case) -> None:
    await reviewed(case.service, case.frd)
    await case.service.ratify(case.frd, revision_seq=await case.seq(), actor=operator())


async def correct(case: Case, thread_id: UUID) -> None:
    await case.service.accept_item(thread_id, operator())


async def changed(case: Case, thread_id: UUID) -> None:
    suggestion = await case.suggest(await case.new_rule(), thread_id)
    await case.service.accept_suggestion(suggestion, operator())


async def not_useful(case: Case, thread_id: UUID) -> None:
    await case.service.reject_item(thread_id, "Nobody does this.", operator())


@pytest.mark.parametrize("answer", [correct, changed, not_useful])
async def test_ratify_waits_for_the_answer(case: Case, answer: Any) -> None:
    thread_id = await case.example()
    with pytest.raises(RatificationRefused, match=OPEN):
        await ratify(case)
    await answer(case, thread_id)
    await ratify(case)


async def test_correct_adds_the_criterion_and_closes_the_example(case: Case) -> None:
    thread_id, before = await case.example(), await case.seq()
    await correct(case, thread_id)
    row = await case.store.latest_revision(case.frd)
    assert row is not None and (row.seq, row.saved_by) == (before + 1, operator().as_str())
    added = await case.item("acceptance-criteria", "AC-ACME-001.3")
    assert (added["requirement"], added["authored_by"]) == (FEE, agent().as_str())
    assert added["criterion"] == {
        "shape": "behavioural",
        "given": "a book that is due on Monday",
        "when": "the reader returns it on Tuesday at 00:01",
        "then": "the fee is one full day",
    }
    assert await case.state(thread_id) == ("accepted", "Confirmed: added as AC-ACME-001.3")
    assert (await case.thread(thread_id)).decided_on_revision == row.id
    assert await case.requests() == ["save"]


async def test_confirm_example_gives_the_revision_and_refuses_another_item(case: Case) -> None:
    row = await case.service.confirm_example(await case.example(), operator())
    assert row.seq == await case.seq()
    block = str((await case.item("functional-requirements", FEE))["block_id"])
    [other] = await case.store.insert_threads(
        [NewThread(uuid4(), case.frd, block, "question", "blocking")]
    )
    with pytest.raises(ValueError, match="is no example"):
        await case.service.confirm_example(other.id, operator())
    with pytest.raises(ValueError, match="only a human"):
        await case.service.confirm_example(await case.example(LEND), agent())


async def test_two_presses_at_the_same_time_add_one_criterion(case: Case) -> None:
    thread_id, before = await case.example(), await case.seq()
    done = await asyncio.gather(
        *(case.service.accept_item(thread_id, operator()) for _ in range(2)),
        return_exceptions=True,
    )
    [error] = [d for d in done if d is not None]
    assert isinstance(error, ValueError) and "not open" in str(error)
    assert await case.seq() == before + 1
    assert (await case.criteria()).count("AC-ACME-001.3") == 1
    assert "AC-ACME-001.4" not in await case.criteria()


@pytest.mark.parametrize("read", ["_open_thread", "example_current"])
async def test_a_second_press_that_loses_after_a_read_says_not_open(
    case: Case, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    """The first press lands after `read` of the second one. Each is a request of its own, with
    its own cache of reads."""
    thread_id, first = await case.example(), AuthoringService(case.store, DECL)
    real, pressed = getattr(case.service, read), False

    async def then_the_first_press(*args: Any) -> Any:
        nonlocal pressed
        found = await real(*args)
        if not pressed:
            pressed = True
            press = first.accept_item(thread_id, operator())
            await asyncio.create_task(press, context=Context())
        return found

    monkeypatch.setattr(case.service, read, then_the_first_press)
    with request_cache(), pytest.raises(ValueError, match="not open"):
        await case.service.confirm_example(thread_id, operator())
    assert (await case.criteria()).count("AC-ACME-001.3") == 1
    assert "AC-ACME-001.4" not in await case.criteria()


async def test_a_rejection_between_the_read_and_the_save_stands(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The revision did not change, so only the required-open thread refuses the save."""
    thread_id, before = await case.example(), await case.seq()
    real = case.store.save_revision

    async def reject_first(*args: Any, **kwargs: Any) -> Any:
        await not_useful(case, thread_id)
        return await real(*args, **kwargs)

    monkeypatch.setattr(case.store, "save_revision", reject_first)
    with pytest.raises(ValueError, match="not open"):
        await correct(case, thread_id)
    assert await case.seq() == before
    assert await case.state(thread_id) == ("rejected", "Nobody does this.")


async def test_correct_waits_for_the_suggestion_of_the_other_answer(case: Case) -> None:
    """The owner sent "Change it" before: the two answers give opposite criteria."""
    thread_id, other = await case.example(), await case.example(LEND)
    suggestion = await case.suggest(await case.new_rule(), thread_id)
    before, criteria = await case.seq(), await case.criteria()
    with pytest.raises(ValueError, match=SUGGESTION_WAITS):
        await correct(case, thread_id)
    assert (await case.seq(), await case.criteria()) == (before, criteria)
    assert (await case.thread(thread_id)).state == "open"
    assert await case.requests() == []
    await correct(case, other)  # the suggestion is not about this example
    await case.service.reject_suggestion(suggestion, "The text is right.", operator())
    await correct(case, thread_id)
    assert await case.state(thread_id) == ("accepted", "Confirmed: added as AC-ACME-001.3")


async def test_a_suggestion_stored_between_the_read_and_the_save_refuses_correct(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored suggestion makes no revision, so the base of the save is still the latest one."""
    thread_id, before = await case.example(), await case.seq()
    real = case.store.save_revision

    async def suggest_first(*args: Any, **kwargs: Any) -> Any:
        await case.suggest(await case.new_rule(), thread_id)
        return await real(*args, **kwargs)

    monkeypatch.setattr(case.store, "save_revision", suggest_first)
    with pytest.raises(ValueError, match=SUGGESTION_WAITS):
        await correct(case, thread_id)
    assert await case.seq() == before
    assert (await case.thread(thread_id)).state == "open"


async def test_a_refused_save_stores_nothing(case: Case) -> None:
    thread_id, before = await case.example(then="it is as in REQ-ACME-099"), await case.seq()
    with pytest.raises(ChecksFailed):
        await correct(case, thread_id)
    assert await case.seq() == before
    assert (await case.thread(thread_id)).state == "open"


async def test_an_example_that_is_out_of_date_is_only_rejected(case: Case) -> None:
    """The fix of another finding adds a criterion to the requirement of the example."""
    thread_id = await case.example()
    assert await case.service.example_current(await case.thread(thread_id))
    fix = await case.suggest([criterion(FEE, "one hour is free")], None)
    await case.service.accept_suggestion(fix, operator())
    before = await case.seq()
    assert (await case.thread(thread_id)).state == "open"
    assert not await case.service.example_current(await case.thread(thread_id))
    with pytest.raises(ValueError, match=OUT_OF_DATE):
        await correct(case, thread_id)
    assert await case.seq() == before
    assert (await case.thread(thread_id)).state == "open"
    await not_useful(case, thread_id)
    assert await case.state(thread_id) == ("rejected", "Nobody does this.")


async def test_a_quote_from_the_prd_keeps_the_example_current(case: Case) -> None:
    from_prd = await case.example(quote="A tracker for orders.")
    from_nowhere = await case.example(LEND, quote="A text of no document.")
    assert await case.service.example_current(await case.thread(from_prd))
    assert not await case.service.example_current(await case.thread(from_nowhere))


async def test_not_useful_asks_for_no_review_and_defer_is_refused(case: Case) -> None:
    thread_id = await case.example()
    assert not can_defer("frd", "blocking", class_=EXAMPLE_CLASS)
    with pytest.raises(ValueError, match="not deferred"):
        await case.service.defer_item(thread_id, "Later.", operator())
    with pytest.raises(ValueError, match="needs a typed reason"):
        await case.service.reject_item(thread_id, " ", operator())
    assert (await case.thread(thread_id)).state == "open"
    await not_useful(case, thread_id)
    assert await case.state(thread_id) == ("rejected", "Nobody does this.")
    assert await case.requests() == []


async def test_an_accepted_suggestion_closes_only_the_example_of_its_run(case: Case) -> None:
    thread_id, other = await case.example(), await case.example(LEND)
    suggestion = await case.suggest(await case.new_rule(), thread_id)
    row = await case.service.accept_suggestion(suggestion, operator())
    assert await case.state(thread_id) == ("answered", f"Changed in revision {row.seq}")
    assert (await case.thread(thread_id)).decided_on_revision == row.id
    assert (await case.thread(other)).state == "open"
    assert await case.service.example_current(await case.thread(other))


async def test_a_suggestion_that_removes_the_requirement_answers_the_example(case: Case) -> None:
    thread_id = await case.example()
    gone = [
        ("functional-requirements", FEE),
        ("acceptance-criteria", "AC-ACME-001.1"),
        ("acceptance-criteria", "AC-ACME-001.2"),
    ]
    deletes = [
        {"section": s, "action": "delete", "after": None,
         "block_id": (await case.item(s, i))["block_id"]}
        for s, i in gone
    ]  # fmt: skip
    suggestion = await case.suggest(deletes, thread_id)
    row = await case.service.accept_suggestion(suggestion, operator())
    assert await case.state(thread_id) == ("answered", f"Changed in revision {row.seq}")


async def test_a_rejected_suggestion_leaves_the_example_open(case: Case) -> None:
    thread_id = await case.example()
    suggestion = await case.suggest(await case.new_rule(), thread_id)
    await case.service.reject_suggestion(suggestion, "Not this rule.", operator())
    assert (await case.thread(thread_id)).state == "open"


async def test_a_suggestion_of_another_run_leaves_the_example_open(case: Case) -> None:
    thread_id = await case.example()
    block = str((await case.item("functional-requirements", FEE))["block_id"])
    [other] = await case.store.insert_threads(
        [NewThread(uuid4(), case.frd, block, "question", "blocking")]
    )
    suggestion = await case.suggest(await case.new_rule(), other.id)
    await case.service.accept_suggestion(suggestion, operator())
    assert {(await case.thread(t)).state for t in (thread_id, other.id)} == {"open"}


async def test_an_edit_by_hand_withdraws_only_the_example_of_its_requirement(case: Case) -> None:
    thread_id, other = await case.example(), await case.example(LEND)
    await case.edit(FEE)
    assert await case.state(thread_id) == ("withdrawn", f"edited in revision {await case.seq()}")
    assert (await case.thread(other)).state == "open"
    assert await case.service.example_current(await case.thread(other))


async def test_the_review_does_not_answer_an_example(case: Case) -> None:
    thread_id = await case.example()
    base = await case.store.latest_revision(case.frd)
    assert base is not None
    run = await case.service.start_run(case.frd, "review", base.id)
    output = {
        "new_items": [], "judgements": [],
        "replies": [{"item": str(thread_id), "body": "It is in the text."}],
        "answered": [{"item": str(thread_id), "quote": STATEMENTS[FEE]}],
    }  # fmt: skip
    with pytest.raises(ChecksFailed) as caught:
        await case.service.apply_review(
            case.frd, output, agent(), run_id=run.id, attempts=1, usage=None,
            started_at=datetime.now(UTC),
        )  # fmt: skip
    [finding] = caught.value.findings
    assert finding.message == "answered 1: only the owner answers an example"
    assert (await case.thread(thread_id)).state == "open"
    messages = await case.service.thread_messages(case.frd)
    assert len([m for m in messages if m.thread_id == thread_id]) == 1


async def edited(case: Case, _: UUID) -> None:
    await case.edit(FEE)


@pytest.mark.parametrize(
    ("answer", "result"),
    [
        (correct, "correct"),
        (changed, "changed"),
        (not_useful, "not_useful"),
        (edited, "withdrawn"),
    ],
)
async def test_each_closed_example_is_counted_one_time(
    case: Case, answer: Any, result: str, measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    thread_id = await case.example()
    await case.example(LEND)
    caplog.set_level(logging.INFO, logger="meridian.application.authoring.example_metrics")
    await answer(case, thread_id)
    points = measured.metrics()[0]["meridian.examples"].data.data_points
    assert [(dict(p.attributes or {}), p.value) for p in points] == [  # type: ignore[union-attr]
        ({"meridian.result": result}, 1)
    ]
    lines = [r.getMessage() for r in caplog.records if "example_metrics" in r.name]
    assert lines == [f"Surprising examples: 1 {result.replace('_', ' ')}"]


async def test_an_example_that_is_settled_before_the_count_is_counted_one_time(
    case: Case, measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a second tab, the owner rejects another example after the save and before the count."""
    thread_id, other = await case.example(), await case.example(LEND)
    real = case.store.accept_suggestion

    async def then_not_useful(*args: Any, **kwargs: Any) -> Any:
        row = await real(*args, **kwargs)
        await not_useful(case, other)
        return row

    monkeypatch.setattr(case.store, "accept_suggestion", then_not_useful)
    await changed(case, thread_id)
    points = measured.metrics()[0]["meridian.examples"].data.data_points
    assert {(p.attributes or {})["meridian.result"]: p.value for p in points} == {  # type: ignore[union-attr]
        "changed": 1, "not_useful": 1,
    }  # fmt: skip
