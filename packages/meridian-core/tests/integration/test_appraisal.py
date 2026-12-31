"""The appraiser on the real store (MERIDIAN-256): what it selects, with which text, and what it
saves. The engine is a fake that answers from the prompt."""

import asyncio
import json
import logging
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder
from test_narrow_review import hand_edit
from test_run_traces import recorded
from test_store_agent_sessions import session
from test_store_ratify import AGENT, payload, query, revision_one
from test_tdd_ratify import chain, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.appraisal import Appraiser, Group
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    named_prompts,
    part_texts,
    review_system,
    session_prompts,
    use_version,
)
from meridian.application.assistants.review_score import measured_reviews
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import CALLS_CLASS, AuthoringService, BlockEdit
from meridian.application.authoring.examples import EXAMPLE_CLASS
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, coder, operator
from meridian.application.ports import AppraisalRow, NewThread, NewThreadMessage, RunRow
from meridian.domain.docmodel import ReviewItem

FULL = {"review_scope": "full"}


class Answering:
    """An engine whose sessions give an answer for each item that the prompt shows."""

    def __init__(self, *, fails: bool = False, waits: float = 0.0, lists: bool = False) -> None:
        self.fails = fails
        self.lists = lists  # an entry in each list of the round, also when nobody asks for it
        self.waits = waits
        self.prompts: list[str] = []
        self.systems: list[str] = []

    async def open_session(self, *, system_prompt: str, output_schema: dict[str, Any],
                           **_: Any) -> "Answering._Session":  # fmt: skip
        self.systems.append(system_prompt)
        return self._Session(self, output_schema)

    class _Session:
        def __init__(self, engine: "Answering", schema: dict[str, Any]) -> None:
            self._engine = engine
            self._schema = schema

        async def turn(self, prompt: str) -> EngineTurn:
            self._engine.prompts.append(prompt)
            await asyncio.sleep(self._engine.waits)
            if self._engine.fails:
                raise RuntimeError("the engine is down")
            entry = {"topic": "T.", "reason": "R.", "quote": "", "sure": True}
            fields = self._schema["properties"]["items"]["items"]["properties"]
            entry |= {k: spec["enum"][0] for k, spec in fields.items() if "enum" in spec}
            out: dict[str, Any] = {"items": [{"n": i["n"], **entry} for i in shown(prompt)]}
            if "not_asked" in self._schema["properties"]:
                out |= {"not_asked": [], "later_text": []}
            if self._engine.lists:
                quote = "0 per week"
                out["not_asked"] = [{"question": "Q?", "why": "W.", "quote": quote, "items": []}]
                out["later_text"] = [{"quote": quote, "document": "tdd", "why": "W."}]
            return EngineTurn(ok=True, structured_output=out, reason=None, usage={})

        async def close(self) -> None: ...


def shown(prompt: str) -> list[dict[str, Any]]:
    """The items of a prompt."""
    part = prompt.split("# The items\n")[1].split("\n# What to do\n")[0]
    found = re.search(r"^\[.*\]$", part, re.DOTALL | re.MULTILINE)
    assert found is not None
    return json.loads(found[0])  # type: ignore[no-any-return]


def notes(prompt: str) -> list[str]:
    return [str(i["note"]) for i in shown(prompt)]


def earlier(prompt: str) -> list[dict[str, Any]]:
    """The earlier items of a prompt."""
    part = prompt.split("# The earlier items\n")[1].split("\n# The items\n")[0]
    found = re.search(r"^\[.*\]$", part, re.DOTALL | re.MULTILINE)
    assert found is not None
    return json.loads(found[0])  # type: ignore[no-any-return]


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def appraiser(
    service: AuthoringService, store: MeridianStore, engine: Any, **settings: Any
) -> Appraiser:
    return Appraiser(service, store, engine, load_declaration(), RunnerSettings(**settings))


def finding(note: str, **over: Any) -> ReviewItem:
    return ReviewItem.model_validate({
        "kind": "question", "rating": "advisory", "section": "goals", "note": note,
        "session": "s-review", **over,
    })  # fmt: skip


async def review(
    service: AuthoringService,
    store: MeridianStore,
    doc_id: UUID,
    items: Sequence[ReviewItem] = (),
    *,
    scope: str = "full",
    declaration: int | None = 31,
    prompts: Sequence[dict[str, object]] = (),
) -> RunRow:
    """A succeeded review run that raised `items`, stored as the runner stores it, with its
    session."""
    base = await store.latest_revision(doc_id)
    assert base is not None
    run = await service.start_run(doc_id, "review", base.id)
    output = {
        "new_items": [i.model_dump(by_alias=True) for i in items],
        "replies": [], "answered": [], "judgements": [],
    }  # fmt: skip
    await service.apply_review(
        doc_id, output, agent(), run_id=run.id, attempts=1, usage={"review_scope": scope},
        started_at=run.started_at, questions=range(len(items)),
    )  # fmt: skip
    await store.add_agent_session(
        session(run.id, session_id="s-review", verb="review", declaration=declaration,
                prompts=[*prompts])
    )  # fmt: skip
    return await service.get_run(run.id)


async def comment(service: AuthoringService, doc_id: UUID, body: str) -> UUID:
    row = (await service.document_view(doc_id)).latest_revision
    assert row is not None
    block = row.content["section_headers"]["goals"]
    return (await service.comment(doc_id, block, body, operator())).id


def kinds(rows: Sequence[AppraisalRow]) -> list[str]:
    return sorted(r.view for r in rows)


async def test_a_round_gives_one_result_for_each_item_and_one_for_the_round(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    run = await review(service, meridian_store, doc_id, [finding("Which week?"), finding("Who?")])
    items = [t.id for t in await service.threads(doc_id)]
    fake = Answering()
    await appraiser(service, meridian_store, recorded(fake, meridian_store)).appraise(doc_id)

    rows = await meridian_store.appraisals([doc_id])
    assert [r.view for r in rows] == ["raised", "raised", "round"]
    assert [r.thread_id for r in rows] == [*items, None]
    assert {r.run_id for r in rows} == {run.id}
    [prompt] = fake.prompts
    assert notes(prompt) == ["Which week?", "Who?"]
    # the engine records the session, with its prompts and with no run
    [session_id] = {r.session_id for r in rows}
    row = (await meridian_store.sessions_by_id([session_id]))[session_id]
    assert (row.verb, row.run_id) == ("appraise", None)
    assert {p["title"] for p in row.prompts} == {"ste", "appraise-system", "appraise", "no-parent"}


async def test_an_item_on_the_prd_from_an_frd_review_gets_two_results(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, frd_id, _ = await chain(service, meridian_store)
    prd_run = await review(service, meridian_store, prd_id)
    item = finding("No limit.", section="features", parent_item="NFR-ACME-001")
    frd_run = await review(
        service, meridian_store, frd_id, [item, finding("Own.", section="features")]
    )
    [on_prd] = [t for t in await service.threads(prd_id) if t.origin_document_id == frd_id]
    fake = Answering()
    judge = appraiser(service, meridian_store, fake)
    await judge.appraise(frd_id)
    await judge.appraise(prd_id)

    of_frd = await meridian_store.appraisals([frd_id])
    assert kinds(of_frd) == ["raised", "raised", "round"]
    [raised] = [r for r in of_frd if r.thread_id == on_prd.id]
    assert (raised.view, raised.run_id) == ("raised", frd_run.id)
    assert {i["note"]: i["raised_on"] for i in shown(fake.prompts[0])} == {
        "No limit.": "prd", "Own.": "frd"
    }  # fmt: skip
    assert "# The parent document: prd" in fake.prompts[0]
    of_prd = await meridian_store.appraisals([prd_id])
    [missed] = [r for r in of_prd if r.view == "missed"]
    assert (missed.thread_id, missed.run_id, missed.missed) == (on_prd.id, prd_run.id, "missed")
    assert kinds(of_prd) == ["missed", "round"]


async def test_a_round_shows_what_was_raised_before_it_and_not_after(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """A review is told not to raise a settled item again, so the agent must see that item."""
    doc_id = await revision_one(service)
    await review(service, meridian_store, doc_id, [finding("Which week?")])
    [first] = await service.threads(doc_id)
    await service.reject_item(first.id, "The week is not a promise.", operator())
    second = await review(service, meridian_store, doc_id, [finding("Who?")])
    await review(service, meridian_store, doc_id, [finding("Of round three.")])
    groups = await appraiser(service, meridian_store, Answering()).groups(doc_id)
    assert [[i.messages[0].body for i in g.earlier] for g in groups] == [
        [], ["Which week?"], ["Which week?", "Who?"]
    ]  # fmt: skip

    fake = Answering()
    await appraiser(service, meridian_store, fake).judge(groups[1])
    assert groups[1].run_id == second.id
    [prompt] = fake.prompts
    assert notes(prompt) == ["Who?"]
    [old] = earlier(prompt)
    assert (old["note"], old["state"], old["state_reason"], old["block"], old["before"]) == (
        "Which week?", "rejected", "The week is not a promise.", first.block_id, 1
    )  # fmt: skip
    assert "Of round three." not in prompt and "s-review" not in prompt


async def test_a_narrow_review_is_not_judged_as_a_whole(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """It read only the changed blocks. Its items are judged as before."""
    doc_id = await revision_one(service)
    run = await review(service, meridian_store, doc_id, [finding("Who?")], scope="narrow")
    fake = Answering(lists=True)
    judge = appraiser(service, meridian_store, fake)
    await judge.appraise(doc_id)
    rows = await meridian_store.appraisals([doc_id])
    assert kinds(rows) == ["raised", "round"] and {r.run_id for r in rows} == {run.id}
    [prompt] = fake.prompts
    assert "read only the changed blocks" in prompt and "not from a review" not in prompt
    await judge.appraise(doc_id)
    assert len(fake.prompts) == 1


async def test_a_missed_item_shows_what_was_raised_on_the_document_before_it(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """`before` says which items came after an earlier one: the last one here came too late for
    the first item."""
    prd_id, frd_id, _ = await chain(service, meridian_store)
    await review(service, meridian_store, prd_id, [finding("No limit?")])
    routed = {"section": "features", "parent_item": "NFR-ACME-001"}
    await review(service, meridian_store, frd_id, [finding("The limit is open.", **routed)])
    await review(service, meridian_store, prd_id, [finding("Narrow.")], scope="narrow")
    await comment(service, prd_id, "You forgot the clerks.")
    await service.raise_items(prd_id, [finding("Too late.")], agent())
    fake = Answering()
    judge = appraiser(service, meridian_store, fake)
    [missed] = [g for g in await judge.groups(prd_id) if g.view == "missed"]
    await judge.judge(missed)
    [prompt] = fake.prompts
    assert notes(prompt) == ["The limit is open.", "You forgot the clerks."]
    assert [(i["note"], i["before"]) for i in earlier(prompt)] == [("No limit?", 1), ("Narrow.", 2)]


async def test_a_miss_counts_against_the_last_full_review(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    await comment(service, doc_id, "Before each review.")
    await review(service, meridian_store, doc_id)
    full = await review(service, meridian_store, doc_id)
    await review(service, meridian_store, doc_id, scope="narrow")
    said = await comment(service, doc_id, "You forgot the clerks.")
    await appraiser(service, meridian_store, Answering()).appraise(doc_id)
    [missed] = [r for r in await meridian_store.appraisals([doc_id]) if r.view == "missed"]
    assert (missed.thread_id, missed.run_id) == (said, full.id)


async def test_what_counts_as_a_problem_found_by_somebody_else(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, frd_id, _ = await chain(service, meridian_store)
    await review(service, meridian_store, prd_id)
    row = await meridian_store.latest_revision(prd_id)
    assert row is not None
    goals = row.content["section_headers"]["goals"]
    await service.comment(prd_id, goals, "An agent says it.", agent())
    await service.raise_items(prd_id, [finding("The coder asks.", session=None)], coder())
    routed = {"section": "features", "parent_item": "NFR-ACME-001"}
    await service.raise_items(frd_id, [finding("Code says it.", session=None, **routed)], agent())
    await service.raise_items(frd_id, [finding("The FRD says it.", **routed)], agent())
    sure = finding("Is it so?", kind="confirmation", **routed)
    await service.raise_items(frd_id, [sure], agent())
    await comment(service, prd_id, "The owner says it.")
    judge = appraiser(service, meridian_store, Answering())
    [missed] = [g for g in await judge.groups(prd_id) if g.view == "missed"]
    assert [i.messages[0].body for i in missed.items] == [
        "The coder asks.", "The FRD says it.", "The owner says it."
    ]  # fmt: skip
    # the FRD's own side of it: only what an agent of the FRD wrote
    [raised] = await judge.groups(frd_id)
    assert [i.messages[0].body for i in raised.items] == ["The FRD says it."]
    await judge.appraise(prd_id)
    assert await judge.groups(prd_id) == []


async def test_a_review_with_no_items_is_judged_once(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    await review(service, meridian_store, doc_id)
    fake = Answering()
    judge = appraiser(service, meridian_store, fake)
    await judge.appraise(doc_id)
    assert kinds(await meridian_store.appraisals([doc_id])) == ["round"]
    await judge.appraise(doc_id)
    assert len(fake.prompts) == 1


async def test_a_review_from_before_the_update_is_not_judged(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    await review(service, meridian_store, doc_id, [finding("Old.", session=None)], declaration=None)
    await comment(service, doc_id, "You forgot the clerks.")
    assert await appraiser(service, meridian_store, Answering()).groups(doc_id) == []


async def test_the_items_of_a_review_wait_for_its_session_row(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """The row comes when the session closes, after the run ends: the items are not of a draft."""
    doc_id = await revision_one(service)
    run = await review(service, meridian_store, doc_id, [finding("Who?")], declaration=None)
    judge = appraiser(service, meridian_store, Answering())
    assert await judge.groups(doc_id) == []
    await meridian_store.add_agent_session(session(run.id, declaration=31))
    [group] = await judge.groups(doc_id)
    assert (group.run_id, len(group.items)) == (run.id, 1)


async def test_an_item_of_a_judged_round_is_not_selected_again(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    run = await review(service, meridian_store, doc_id, [finding("Who?")])
    await meridian_store.add_appraisals([
        AppraisalRow(
            id=uuid4(), document_id=doc_id, view="round", run_id=run.id, thread_id=None,
            session_id="s", topic="", reason="", quote="", need=None, document=None, form=None,
            missed=None, threads=(), sure=True, created_at=datetime.now(UTC),
        )
    ])  # fmt: skip
    assert await appraiser(service, meridian_store, Answering()).groups(doc_id) == []


async def test_two_appraisals_at_the_same_time_give_one_result(
    service: AuthoringService, meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture
) -> None:
    doc_id = await revision_one(service)
    await review(service, meridian_store, doc_id, [finding("Who?")])
    await comment(service, doc_id, "You forgot the clerks.")
    fake = Answering(waits=0.05)
    judge = appraiser(service, meridian_store, fake)
    with caplog.at_level(logging.WARNING):
        await asyncio.gather(judge.appraise(doc_id), judge.appraise(doc_id))
    assert len(fake.prompts) == 4  # both worked
    assert kinds(await meridian_store.appraisals([doc_id])) == ["missed", "raised", "round"]
    assert caplog.records == []


async def test_drafting_items_have_no_round(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """One group for each text: the proposal of the draft, and the revision after it."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    drafted = finding("In the draft?", session="s-draft").model_dump(by_alias=True)
    proposal = await service.submit_draft(doc.id, payload([drafted]), AGENT)
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await hand_edit(service, meridian_store, doc.id, "goals", success_metric="1 per week")
    await service.raise_items(doc.id, [finding("In the revision?")], agent())
    fake = Answering()
    judge = appraiser(service, meridian_store, fake)
    await judge.appraise(doc.id)

    rows = await meridian_store.appraisals([doc.id])
    assert [(r.view, r.run_id) for r in rows] == [("raised", None)] * 2
    draft, revision = fake.prompts
    assert (notes(draft), notes(revision)) == (["In the draft?"], ["In the revision?"])
    assert "0 per week" in draft and "1 per week" in revision
    await judge.appraise(doc.id)
    assert len(fake.prompts) == 2


async def test_a_drafting_item_on_a_parent_has_the_texts_of_its_time(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, frd_id, _ = await chain(service, meridian_store)
    routed = finding("No limit.", section="features", parent_item="NFR-ACME-001")
    await service.raise_items(frd_id, [routed], agent())
    old = await meridian_store.latest_revision(frd_id)
    await comment(service, prd_id, "Later.")
    goals = await meridian_store.latest_revision(prd_id)
    assert old is not None and goals is not None
    await service.add_item(
        prd_id, "nfrs", {"label": "N9", "statement": "A later one.", "target": "T"},
        base_seq=goals.seq, actor=operator(),
    )  # fmt: skip
    [group] = await appraiser(service, meridian_store, Answering()).groups(frd_id)
    assert (group.view, group.run_id, group.items[0].raised_on) == ("raised", None, "prd")
    assert "FEAT-ACME-01" in group.text
    [(parent, text)] = group.parents
    assert parent == "prd" and "NFR-ACME-001" in text and "A later one." not in text


async def test_the_parents_go_from_the_top_down(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    _, _, tdd_id = await chain(service, meridian_store)
    await review(service, meridian_store, tdd_id)
    [group] = await appraiser(service, meridian_store, Answering()).groups(tdd_id)
    assert (group.doc_type, [t for t, _ in group.parents]) == ("tdd", ["prd", "frd"])


async def test_an_item_written_by_code_is_not_judged(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """Also not: a confirmation, the list of the agent's own calls, and an example."""
    doc_id = await revision_one(service)
    given = [
        finding("By code.", session=None),
        finding("Is it so?", kind="confirmation"),
        finding("By an agent."),
    ]
    await service.raise_items(doc_id, given, agent())
    block = (await service.threads(doc_id))[0].block_id
    revision = await meridian_store.latest_revision(doc_id)
    assert revision is not None
    calls = NewThread(
        id=uuid4(), document_id=doc_id, block_id=block, kind="question", class_=CALLS_CLASS,
        severity="blocking", raised_on_revision=revision.id, session_id="s-1",
    )  # fmt: skip
    message = NewThreadMessage(uuid4(), calls.id, "The agent's calls", agent().as_str())
    example = replace(calls, id=uuid4(), class_=EXAMPLE_CLASS)
    shown = NewThreadMessage(uuid4(), example.id, "A book due on Monday", agent().as_str())
    await meridian_store.insert_threads([calls, example], [message, shown])
    fake = Answering()
    await appraiser(service, meridian_store, fake).appraise(doc_id)
    [prompt] = fake.prompts
    assert notes(prompt) == ["By an agent."]


async def test_a_failed_session_leaves_the_items(
    service: AuthoringService, meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture
) -> None:
    doc_id = await revision_one(service)
    await review(service, meridian_store, doc_id, [finding("Who?")])
    fake = Answering(fails=True)
    judge = appraiser(service, meridian_store, fake)
    await judge.appraise(doc_id)
    assert await meridian_store.appraisals([doc_id]) == []
    assert "a group was not appraised" in caplog.text
    fake.fails = False
    await judge.appraise(doc_id)
    assert kinds(await meridian_store.appraisals([doc_id])) == ["raised", "round"]


async def test_an_unknown_document_does_not_raise(
    service: AuthoringService, meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture
) -> None:
    await appraiser(service, meridian_store, Answering()).appraise(uuid4())
    assert "were not read" in caplog.text


async def test_the_time_limit_leaves_the_items(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    await review(service, meridian_store, doc_id, [finding("Who?")])
    limits = {"appraise": Limits(time_cap_seconds=0.05)}
    judge = appraiser(service, meridian_store, Answering(waits=30), limits=limits)
    await asyncio.wait_for(judge.appraise(doc_id), 10)
    assert await meridian_store.appraisals([doc_id]) == []
    assert len(await judge.groups(doc_id)) == 1


async def test_it_works_while_a_run_holds_the_document(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    done = await review(service, meridian_store, doc_id, [finding("Who?")])
    running = await service.start_run(doc_id, "review", done.base_revision_id)
    await service.raise_items(doc_id, [finding("Of the running one.")], agent(), run_id=running.id)
    fake = Answering()
    await appraiser(service, meridian_store, fake).appraise(doc_id)
    rows = await meridian_store.appraisals([doc_id])
    assert kinds(rows) == ["raised", "round"] and {r.run_id for r in rows} == {done.id}
    assert "Of the running one." not in fake.prompts[0]
    assert await service.get_run(running.id) == running


async def test_the_text_is_the_one_of_that_time(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, frd_id, _ = await chain(service, meridian_store)
    await review(service, meridian_store, frd_id)
    await review(service, meridian_store, prd_id, [finding("Who?")])
    await hand_edit_first_goal(service, meridian_store, prd_id)
    await comment(service, prd_id, "You forgot the clerks.")
    fake = Answering()
    judge = appraiser(service, meridian_store, fake)
    await judge.appraise(prd_id)
    await judge.appraise(frd_id)
    assert len(fake.prompts) == 3  # the round, the missed one, and the FRD with its parent
    assert all("0 per week" in p and "A later metric" not in p for p in fake.prompts)


async def test_a_parent_is_the_ratified_text_that_the_agent_read(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """An edit of the PRD counts for its FRD after the next ratification. The TDD reads the PRD
    that the ratified FRD pins, so for the TDD it does not count at all."""
    prd_id, frd_id, tdd_id = await chain(service, meridian_store)
    await hand_edit_first_goal(service, meridian_store, prd_id)
    await review(service, meridian_store, frd_id)
    await service.raise_items(frd_id, [finding("Of a step.", section="features")], agent())
    await ratify(service, meridian_store, prd_id)
    await review(service, meridian_store, frd_id)
    await review(service, meridian_store, tdd_id)
    judge = appraiser(service, meridian_store, Answering())

    before, after, step = await judge.groups(frd_id)
    assert (before.run_id is None, after.run_id is None, step.run_id) == (False, False, None)
    edited = ["A later metric" in dict(g.parents)["prd"] for g in (before, after, step)]
    assert edited == [False, True, False]
    [of_tdd] = await judge.groups(tdd_id)
    assert "0 per week" in dict(of_tdd.parents)["prd"]


async def hand_edit_first_goal(
    service: AuthoringService, store: MeridianStore, doc_id: UUID
) -> None:
    row = await store.latest_revision(doc_id)
    assert row is not None
    goal = row.content["structured"]["goals"][0]
    fields = {"outcome": goal["outcome"], "success_metric": "A later metric"}
    await service.save(
        doc_id, base_seq=row.seq, proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=goal["block_id"], fields=fields)],
    )  # fmt: skip


async def test_the_text_has_no_research_and_no_evidence_marker(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    cite = "[evidence: binnacle:adr:7]"
    claim = {"block_id": "r1", "authored_by": "agent:x", "id": "RES-ACME-01", "claim": "SECRET"}
    await query(
        meridian_store,
        "UPDATE {s}.revision SET content = jsonb_set(jsonb_set(content,"
        " '{{structured,research}}', %s::jsonb), '{{structured,goals,0,outcome}}', %s::jsonb)"
        " WHERE document_id = %s",
        json.dumps([claim]), json.dumps(f"No lost orders {cite}."), doc_id,
    )  # fmt: skip
    await review(service, meridian_store, doc_id, [finding(f"Who? {cite}")])
    fake = Answering()
    await appraiser(service, meridian_store, fake).appraise(doc_id)
    [prompt] = fake.prompts
    assert "SECRET" not in prompt and "[evidence:" not in prompt
    assert "outcome: No lost orders.;" in prompt and notes(prompt) == ["Who?"]


async def test_only_a_saved_full_review_is_given_on(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    await service.raise_items(doc_id, [finding("Of the draft.")], agent())
    full = await review(service, meridian_store, doc_id, [finding("Who?")])
    await review(service, meridian_store, doc_id, [finding("Narrow.")], scope="narrow")
    await comment(service, doc_id, "You forgot the clerks.")
    given: list[tuple[Group, Sequence[AppraisalRow]]] = []

    async def on_judged(group: Group, rows: Sequence[AppraisalRow]) -> None:
        saved = await meridian_store.appraisals([doc_id])
        assert {r.id for r in rows} <= {r.id for r in saved}
        given.append((group, rows))

    settings = RunnerSettings()
    judge = Appraiser(
        service, meridian_store, Answering(), load_declaration(), settings, on_judged
    )  # fmt: skip
    groups = await judge.groups(doc_id)
    assert len(groups) == 4
    await judge.judge(groups[0])  # an answer that is not saved
    assert given == []
    await judge.appraise(doc_id)
    [(group, rows)] = given
    assert (group.run_id, kinds(rows)) == (full.id, ["raised", "round"])


async def test_an_error_after_the_save_is_logged_and_breaks_nothing(
    service: AuthoringService, meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture
) -> None:
    doc_id = await revision_one(service)
    for note in ("Who?", "When?"):
        await review(service, meridian_store, doc_id, [finding(note)])

    async def fails(*_: object) -> None:
        raise RuntimeError("no metric")

    settings = RunnerSettings()
    await Appraiser(
        service, meridian_store, Answering(), load_declaration(), settings, fails
    ).appraise(doc_id)
    assert kinds(await meridian_store.appraisals([doc_id])) == [
        "raised",
        "raised",
        "round",
        "round",
    ]
    assert len(caplog.records) == 2 and "a group was not appraised" not in caplog.text


async def test_the_runner_measures_the_review_with_the_version_of_its_text(
    service: AuthoringService, meridian_store: MeridianStore, measured: MetricRecorder
) -> None:
    """The version in use can be another one when the review is judged."""
    doc_id = await revision_one(service)
    use_version(part_texts(REVIEW_PARTS) | {"review-find.md": "New."}, 99)
    with session_prompts() as listed:
        review_system()
    await review(
        service, meridian_store, doc_id, [finding("Who?")], prompts=named_prompts(listed)
    )  # fmt: skip
    use_version(None)
    runner = DraftRunner(
        service, load_declaration(), Answering(), appraisals=meridian_store,  # type: ignore[arg-type]
        on_judged=measured_reviews(meridian_store),
    )  # fmt: skip
    for _ in range(2):  # the second one has nothing to judge
        await runner.appraise(doc_id)
    [point] = measured.metrics()[0]["meridian.evaluation.score"].data.data_points
    assert (point.count, point.sum) == (1, 1.0)  # type: ignore[union-attr]
    names = ("step", "text", "case")
    assert [(point.attributes or {})[f"meridian.improvement.{n}"] for n in names] == [
        "real", "v99", "prd"
    ]  # fmt: skip
