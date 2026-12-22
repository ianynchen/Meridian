# ruff: noqa: F811 -- the fixtures of test_decisions are imported and used by name
"""The promoted decisions, the page of one decision and the change of scope over HTTP
(MERIDIAN-232): real Postgres and Binnacle, as `test_decisions_queue.py`."""

import asyncio
from uuid import UUID, uuid4

import httpx
import pytest
from binnacle_core import Actor, Binnacle, NewDecision, Ref
from test_decisions import Pinning, binnacle, deps  # noqa: F401 -- the fixtures
from test_decisions_queue import scope  # noqa: F401 -- the fixture

from meridian.adapters.api import AppDeps
from meridian.application.identity import operator

NOT_IN_FORCE = "Only a promoted decision in force can change what it applies to."


async def promoted(
    binnacle: Binnacle, outcome: str, system: str, supersedes: list[UUID] | None = None
) -> UUID:
    made = await binnacle.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome=outcome,
            reasoning="r",
            source="t",
            refs=[Ref(role="subject", kind="system", identifier=system)],
            supersedes=supersedes or [],
        ),
        operator(),
    )
    return made.decision_id


async def test_the_list_the_page_and_the_change(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    old = await promoted(binnacle, "Old rule", scope["system"])
    newer = await promoted(binnacle, "Newer rule", scope["system"], [old])

    shown = (await client.get("/decisions/all")).json()  # not read as an id
    assert [r["decision_id"] for r in shown] == [str(newer)]
    assert [e["name"] for e in shown[0]["applies"]] == ["Shop"]

    page = (await client.get(f"/decisions/{old}")).json()
    assert page["state"] == "replaced" and page["in_force"] is False
    assert [(r["name"], r["decision_id"]) for r in page["relations"]] == [
        ("replaced_by", str(newer))
    ]
    assert page["options"] == []

    done = await client.post(
        f"/decisions/{newer}/scope", json={"systems": [], "modules": [scope["module"]]}
    )
    assert done.status_code == 200, done.text
    assert done.json()["decision_id"] != str(newer)
    assert (await client.get(f"/decisions/{newer}")).json()["state"] == "replaced"
    now = (await client.get("/decisions/all")).json()
    assert [r["decision_id"] for r in now] == [done.json()["decision_id"]]


async def test_the_refusals(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    assert (await client.get(f"/decisions/{uuid4()}")).status_code == 404
    assert (await client.get("/decisions/not-a-uuid")).status_code == 422
    assert (
        await client.post(f"/decisions/{uuid4()}/scope", json={"systems": [scope["system"]]})
    ).status_code == 404

    same = await client.post(f"/decisions/{did}/scope", json={"systems": [scope["system"]]})
    assert same.status_code == 422
    assert same.json()["detail"] == "The decision applies to this now."

    first = await client.post(f"/decisions/{did}/scope", json={"modules": [scope["module"]]})
    assert first.status_code == 200
    again = await client.post(f"/decisions/{did}/scope", json={"modules": [scope["module"]]})
    assert again.status_code == 409
    assert again.json()["detail"] == NOT_IN_FORCE


async def test_the_not_pinned_list(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    await promoted(binnacle, "Pinned", scope["system"])
    free = await binnacle.record_long_term(
        NewDecision(domain="architecture", scenario="s", outcome="Free", reasoning="r", source="t"),
        operator(),
    )
    got = await client.get("/decisions/unpinned")  # not read as an id
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["pass"] == {"state": "idle", "left": 1, "error": None}
    assert [(r["decision_id"], r["outcome"], r["proposal"]) for r in body["rows"]] == [
        (str(free.decision_id), "Free", None)
    ]


async def test_the_pass_starts_once_and_the_page_shows_it(
    client: httpx.AsyncClient, binnacle: Binnacle, deps: AppDeps
) -> None:
    assert deps.pin_pass is not None
    pinning = deps.pin_pass._propose
    assert isinstance(pinning, Pinning)
    await binnacle.record_long_term(
        NewDecision(domain="architecture", scenario="s", outcome="Free", reasoning="r", source="t"),
        operator(),
    )
    first = await client.post("/decisions/unpinned/propose")
    assert first.status_code == 202, first.text
    again = await client.post("/decisions/unpinned/propose")
    assert again.status_code == 409 and again.json()["detail"] == "The pass runs already."
    running = (await client.get("/decisions/unpinned")).json()["pass"]
    assert running == {"state": "running", "left": 1, "error": None}
    pinning.go.set()
    for _ in range(200):
        if (await client.get("/decisions/unpinned")).json()["pass"]["state"] == "idle":
            break
        await asyncio.sleep(0.01)
    else:
        raise AssertionError("the pass did not end")
    assert pinning.batches == [1]


async def test_the_scope_change_sets_the_domain(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    bad = await client.post(
        f"/decisions/{did}/scope", json={"systems": [scope["system"]], "domain": "nope"}
    )
    assert bad.status_code == 422
    assert bad.json()["detail"] == "The domain is not registered."


async def test_discard_sends_the_reason_and_the_page_shows_it(
    client: httpx.AsyncClient,
    binnacle: Binnacle,
    deps: AppDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert deps.discarder is not None
    did = await promoted(binnacle, "Rule", str(uuid4()))
    real = deps.discarder.discard
    seen: list[tuple[UUID, str, Actor]] = []

    async def spy(decision_id: UUID, reason: str, actor: Actor) -> None:
        seen.append((decision_id, reason, actor))
        await real(decision_id, reason, actor)

    monkeypatch.setattr(deps.discarder, "discard", spy)
    done = await client.post(f"/decisions/{did}/discard", json={"reason": "Not a decision."})
    assert done.status_code == 204, done.text
    assert seen == [(did, "Not a decision.", operator())]
    page = (await client.get(f"/decisions/{did}")).json()
    assert page["state"] == "discarded" and page["in_force"] is False
    assert page["discarded"]["reason"] == "Not a decision."
    assert page["discarded"]["at"]


async def test_the_page_of_a_decision_in_force_has_no_discarded(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    assert (await client.get(f"/decisions/{did}")).json()["discarded"] is None


async def test_the_refusals_of_discard(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    blank = await client.post(f"/decisions/{did}/discard", json={"reason": "  "})
    assert blank.status_code == 422 and blank.json()["detail"] == "Give a reason."
    assert (await client.post(f"/decisions/{did}/discard", json={})).status_code == 422
    assert (
        await client.post(f"/decisions/{uuid4()}/discard", json={"reason": "r"})
    ).status_code == 404
    assert (await client.post(f"/decisions/{did}/discard", json={"reason": "r"})).status_code == 204
    again = await client.post(f"/decisions/{did}/discard", json={"reason": "r"})
    assert again.status_code == 409
    assert again.json()["detail"] == "Only a promoted decision in force can be discarded."
