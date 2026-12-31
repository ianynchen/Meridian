"""A surprising example on the page of an FRD (MERIDIAN-295): its parts, whether it is current,
and why a review made none."""

from collections import Counter
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import FakeEngine
from test_documents import settle
from test_page_queries import queries
from test_slice2 import detail, turn
from test_slice3 import EMPTY_REVIEW, extracted

from meridian.adapters.api import AppDeps
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring.examples import EXAMPLE_CLASS, Example, note_of, read_of
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent
from meridian.application.ports import NewThread, NewThreadMessage
from meridian.domain.authoring import StoredContent

STATEMENT = "The system charges a fee for each calendar day that a book is late."
PARTS = {
    "quote": STATEMENT,
    "given": "a book that is due on Monday",
    "when": "the reader returns it on Tuesday at 00:01",
    "then": "the fee is one full day",
    "why": "one minute costs the same as a full day.",
    "proposal": "Add a grace period of one hour.",
}


async def add(client: httpx.AsyncClient, frd: str, section: str, fields: dict[str, Any]) -> None:
    seq = (await detail(client, frd))["revision"]["seq"]
    added = await client.post(
        f"/documents/{frd}/sections/{section}/items", json={"fields": fields, "base_seq": seq}
    )
    assert added.status_code == 201, added.text


async def an_frd(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    """An FRD with a requirement for each of its two features, REQ-ACME-001 and -002."""
    _, frd = await extracted(client, engine, deps)
    for s in (await detail(client, frd))["suggestions"]:
        assert (await client.post(f"/suggestions/{s['id']}/accept")).status_code == 200
    for n in (1, 2):
        await add(
            client,
            frd,
            "functional-requirements",
            {"statement": STATEMENT, "feature": f"FEAT-ACME-0{n}"},
        )
    return frd


async def an_example(store: MeridianStore, frd: str, requirement: str = "REQ-ACME-001") -> str:
    """An open example, stored as a review stores it."""
    row = await store.latest_revision(UUID(frd))
    assert row is not None
    stored = StoredContent.model_validate(row.content)
    read = read_of(stored, requirement, load_declaration().normalization)
    example = Example(requirement=requirement, **PARTS, read=read)
    block = next(
        str(i["block_id"])
        for i in stored.structured["functional-requirements"]
        if i["id"] == requirement
    )
    thread = NewThread(
        uuid4(), UUID(frd), block, "question", "blocking", EXAMPLE_CLASS,
        raised_on_revision=row.id, example=example.as_json(),
    )  # fmt: skip
    note = NewThreadMessage(uuid4(), thread.id, note_of(example), agent().as_str())
    await store.insert_threads([thread], [note])
    return str(thread.id)


async def item(client: httpx.AsyncClient, frd: str, item_id: str) -> dict[str, Any]:
    return next(i for i in (await detail(client, frd))["items"] if i["id"] == item_id)


async def test_an_example_has_its_parts_and_goes_out_of_date(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    frd = await an_frd(client, engine, deps)
    example = await an_example(meridian_store, frd)

    shown = await item(client, frd, example)
    assert shown["example"] == {"requirement": "REQ-ACME-001", **PARTS, "current": True}
    assert shown["can_defer"] is False  # the service refuses it
    others = [i for i in (await detail(client, frd))["items"] if i["id"] != example]
    assert others and all(i["example"] is None for i in others)

    await add(
        client,
        frd,
        "acceptance-criteria",
        {"requirement": "REQ-ACME-001", "criterion": {"shape": "invariant", "always": "Free."}},
    )
    assert (await item(client, frd, example))["example"]["current"] is False


async def test_a_confirmed_example_keeps_its_parts_and_says_what_was_added(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    frd = await an_frd(client, engine, deps)
    example = await an_example(meridian_store, frd)

    assert (await client.post(f"/items/{example}/accept")).status_code == 204

    shown = await item(client, frd, example)
    assert (shown["state"], shown["reason"]) == (
        "accepted",
        "Confirmed: added as AC-ACME-001.1",
    )
    assert shown["example"]["then"] == PARTS["then"]


async def test_more_examples_send_no_more_queries(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    frd = await an_frd(client, engine, deps)
    await an_example(meridian_store, frd)
    one = await queries(client, meridian_store, f"/documents/{frd}")
    await an_example(meridian_store, frd, "REQ-ACME-002")
    two = await queries(client, meridian_store, f"/documents/{frd}")
    assert len(one) == len(two)
    assert [q for q, n in Counter(two).items() if n > 1] == []


async def reviewed(client: httpx.AsyncClient, deps: AppDeps, frd: str) -> dict[str, Any]:
    started = await client.post(f"/documents/{frd}/review")
    assert started.status_code == 202, started.text
    await settle(deps)
    shown = await detail(client, frd)
    assert shown["run"]["state"] == "succeeded", shown["run"]
    return shown


@pytest.fixture
def deps(deps: AppDeps, engine: FakeEngine) -> AppDeps:
    """With the examples on, as `serve` has them by default."""
    settings = RunnerSettings(web_lookups=True, examples_pass=True)
    runner = DraftRunner(deps.service, deps.declaration, engine, settings=settings)
    return replace(deps, coordinator=RunCoordinator(runner))


async def test_the_page_says_why_the_last_review_made_no_examples(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd = await an_frd(client, engine, deps)
    assert (await detail(client, frd))["examples_failed"] is None

    broken = EngineTurn(ok=False, structured_output=None, reason="time is over", usage={})
    engine.script = [turn(EMPTY_REVIEW), *[broken] * 4]
    assert "time is over" in (await reviewed(client, deps, frd))["examples_failed"]

    # a later run of another kind does not hide it: the examples are still not made
    engine.script = [turn({"suggestions": [], "review_items": []})]
    assert (
        await client.post(f"/documents/{frd}/revise", json={"note": "Look again."})
    ).status_code == 202
    await settle(deps)
    assert "time is over" in (await detail(client, frd))["examples_failed"]

    engine.script = [turn(EMPTY_REVIEW), turn({"examples": []})]
    assert (await reviewed(client, deps, frd))["examples_failed"] is None
