"""The answer "Change it" on a surprising example, through the routes (MERIDIAN-295)."""

from dataclasses import replace
from typing import Any

import httpx
import pytest
from conftest import FakeEngine
from test_documents import settle
from test_slice2 import detail, turn
from test_slice3 import EMPTY_REVIEW, extracted

from meridian.adapters.api import AppDeps
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings

FEE = "REQ-ACME-001"
STATEMENT = "The system charges a fee for each calendar day that a book is late."
EXAMPLE = {
    "requirement": FEE,
    "quote": STATEMENT,
    "given": "a book that is due on Monday",
    "when": "the reader returns it on Tuesday at 00:01",
    "then": "the fee is one full day",
    "why": "One minute costs the same as a full day.",
    "proposal": "Add a grace period of one hour.",
}


@pytest.fixture
def deps(deps: AppDeps, engine: FakeEngine) -> AppDeps:
    """With the examples on, as `serve` has them by default."""
    settings = RunnerSettings(web_lookups=True, examples_pass=True)
    runner = DraftRunner(deps.service, deps.declaration, engine, settings=settings)
    return replace(deps, coordinator=RunCoordinator(runner))


def new_rule(block_id: str) -> dict[str, Any]:
    """The changed statement, and the case with its new result."""
    rule = {"label": FEE, "statement": "One hour is free.", "feature": "FEAT-ACME-01"}
    case = {"shape": "behavioural", "given": EXAMPLE["given"], "when": EXAMPLE["when"]}
    criterion = {"label": "NEW-1", "requirement": FEE, "criterion": case | {"then": "it is free"}}
    changes = [
        {"section": "functional-requirements", "action": "replace", "block_id": block_id,
         "after": None, "item": rule},
        {"section": "acceptance-criteria", "action": "insert", "block_id": None,
         "after": None, "item": criterion},
    ]  # fmt: skip
    return {"suggestions": [{"reason": "Per the answer.", "changes": changes}], "review_items": []}


async def test_reply_suggest_and_accept_change_the_rule_and_answer_the_example(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    _, frd = await extracted(client, engine, deps)
    for s in (await detail(client, frd))["suggestions"]:
        assert (await client.post(f"/suggestions/{s['id']}/accept")).status_code == 200
    fields = {"statement": STATEMENT, "feature": "FEAT-ACME-01"}
    seq = (await detail(client, frd))["revision"]["seq"]
    added = await client.post(
        f"/documents/{frd}/sections/functional-requirements/items",
        json={"fields": fields, "base_seq": seq},
    )
    assert added.status_code == 201, added.text
    engine.script = [turn(EMPTY_REVIEW), turn({"examples": [EXAMPLE]})]
    assert (await client.post(f"/documents/{frd}/review")).status_code == 202
    await settle(deps)
    [example] = [i for i in (await detail(client, frd))["items"] if i["item_class"] == "example"]

    reply = {"body": "Add a grace period of one hour."}
    assert (await client.post(f"/items/{example['id']}/reply", json=reply)).status_code == 204
    engine.script = [turn(new_rule(example["block_id"]))]
    assert (await client.post(f"/items/{example['id']}/suggest")).status_code == 202
    await settle(deps)
    [suggestion] = (await detail(client, frd))["suggestions"]
    accepted = await client.post(f"/suggestions/{suggestion['id']}/accept")
    assert accepted.status_code == 200, accepted.text

    shown = await detail(client, frd)
    [closed] = [i for i in shown["items"] if i["id"] == example["id"]]
    seq = shown["revision"]["seq"]
    assert (closed["state"], closed["reason"]) == ("answered", f"Changed in revision {seq}")
    blocks = {b["label"]: b["fields"] for section in shown["sections"] for b in section["blocks"]}
    assert blocks[FEE]["statement"] == "One hour is free."
    added_case = blocks["AC-ACME-001.1"]
    assert (added_case["requirement"], added_case["criterion"]["then"]) == (FEE, "it is free")
