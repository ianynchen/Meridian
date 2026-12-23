# ruff: noqa: F811 -- the fixtures of test_decisions are imported and used by name
"""The promoted decisions, the page of one decision, its deferrals and the change of scope over HTTP
(MERIDIAN-232, MERIDIAN-223): real Postgres and Binnacle, as `test_decisions_queue.py`."""

import asyncio
from dataclasses import replace
from uuid import UUID, uuid4

import httpx
import pytest
from binnacle_core import Actor, Binnacle, NewDecision, Ref
from test_decisions import Pinning, binnacle, deps  # noqa: F401 -- the fixtures
from test_decisions_queue import scope  # noqa: F401 -- the fixture

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.decisions.ports import NewDeferral
from meridian.application.development.ports import NewEvent, NewFinding, NewRun
from meridian.application.identity import operator

BOTH = {"readers": ["design", "code"]}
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
        f"/decisions/{newer}/scope", json={**BOTH, "systems": [], "modules": [scope["module"]]}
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
        await client.post(
            f"/decisions/{uuid4()}/scope", json={**BOTH, "systems": [scope["system"]]}
        )
    ).status_code == 404

    same = await client.post(f"/decisions/{did}/scope", json={**BOTH, "systems": [scope["system"]]})
    assert same.status_code == 422
    assert same.json()["detail"] == "The decision applies to this now."

    first = await client.post(
        f"/decisions/{did}/scope", json={**BOTH, "modules": [scope["module"]]}
    )
    assert first.status_code == 200
    again = await client.post(
        f"/decisions/{did}/scope", json={**BOTH, "modules": [scope["module"]]}
    )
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
        f"/decisions/{did}/scope", json={**BOTH, "systems": [scope["system"]], "domain": "nope"}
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


REVISION = {
    "outcome": "Retry 5 times", "scenario": "s", "reasoning": "r", "domain": "architecture", **BOTH,
}  # fmt: skip


async def test_the_change_of_a_decision(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Retry 3 times", scope["system"])
    url, body = f"/decisions/{did}/revision", {**REVISION, "systems": [scope["system"]]}
    part = await client.post(
        url, json={**body, "relation": "partially_replaces", "part": "the count"}
    )
    assert part.status_code == 200, part.text
    done = await client.post(url, json=body)  # "replaces" is the default
    assert done.status_code == 200, done.text
    page = (await client.get(f"/decisions/{done.json()['decision_id']}")).json()
    assert (page["outcome"], page["in_force"]) == ("Retry 5 times", True)
    assert [(r["name"], r["decision_id"]) for r in page["relations"]] == [("replaces", str(did))]


async def test_the_refusals_of_the_change(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Retry 3 times", scope["system"])
    url, body = f"/decisions/{did}/revision", {**REVISION, "systems": [scope["system"]]}
    same = await client.post(url, json={**body, "outcome": "Retry 3 times"})
    assert same.status_code == 422
    assert same.json()["detail"] == "The text is the same as now."
    assert (await client.post(url, json={**body, "relation": "new"})).status_code == 422
    assert (await client.post(f"/decisions/{uuid4()}/revision", json=body)).status_code == 404


@pytest.mark.parametrize(
    ("relation", "text"),
    [
        ("replaces", "Only a promoted decision in force can be changed."),
        ("supplements", "This decision is recorded already."),
    ],
)
async def test_the_second_of_two_fast_submits_is_a_409(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str], relation: str, text: str
) -> None:
    did = await promoted(binnacle, "Retry 3 times", scope["system"])
    body = {**REVISION, "systems": [scope["system"]], "relation": relation}
    first, second = sorted(
        await asyncio.gather(
            *(client.post(f"/decisions/{did}/revision", json=body) for _ in range(2))
        ),
        key=lambda r: r.status_code,
    )
    assert (first.status_code, second.status_code) == (200, 409)
    assert second.json()["detail"] == text


async def test_a_decision_is_recorded_by_hand(
    client: httpx.AsyncClient, scope: dict[str, str]
) -> None:
    body = {**REVISION, "everything": True, "readers": ["design"]}
    done = await client.post("/decisions", json=body)
    assert done.status_code == 200, done.text
    page = (await client.get(f"/decisions/{done.json()['decision_id']}")).json()
    assert (page["outcome"], page["in_force"], page["readers"]) == (
        "Retry 5 times", True, ["design"],
    )  # fmt: skip
    assert [e["kind"] for e in page["applies"]] == ["everything"]
    assert page["relations"] == []
    again = await client.post("/decisions", json=body)
    assert again.status_code == 409
    assert again.json()["detail"] == "This decision is recorded already."


@pytest.mark.parametrize(
    ("over", "text"),
    [
        ({"everything": False}, "Select Everything, or at least one system or module."),
        ({"readers": []}, "Select who reads it."),
        ({"outcome": " "}, "Write the decision, its context and its reasoning."),
        ({"domain": "nowhere"}, "The domain is not registered."),
    ],
)
async def test_a_decision_by_hand_is_refused_with_a_text(
    client: httpx.AsyncClient, over: dict[str, object], text: str
) -> None:
    sent = await client.post("/decisions", json={**REVISION, "everything": True, **over})
    assert sent.status_code == 422
    assert sent.json()["detail"] == text


async def deferred(
    store: MeridianStore, deps: AppDeps, decision: UUID, scope: dict[str, str]
) -> UUID:
    """A deferral of `decision`, found by the run of WO-1; the id of the TDD of the run."""
    doc = await deps.service.create_document(
        doc_type="prd", title="T", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    [repo] = await store.repos()
    [run] = await store.start_development(
        doc.id, 1,
        [NewRun(uuid4(), uuid4(), "api", "WO-1", "Import orders", repo.id, "b", "main", "small")],
    )  # fmt: skip
    [finding] = await store.add_findings(
        run.id, [NewFinding("decision", "important", "no retry")], round=0, sha="h",
        actor="agent:x", stage="pr",
    )  # fmt: skip
    deferral = NewDeferral(
        decision_id=decision, repo_id=repo.id, module_id=UUID(scope["module"]), path="store.py",
        line=88, quote="call()", difference="no retry", reason="A one-off import.", run_id=run.id,
        tdd_id=doc.id, work_order="WO-1", deferred_by=operator().as_str(),
    )  # fmt: skip
    await store.defer_finding(finding.id, deferral, NewEvent(operator().as_str(), "defer", "h"))
    return doc.id


async def test_the_deferrals_of_a_decision_and_the_close(
    client: httpx.AsyncClient, binnacle: Binnacle, deps: AppDeps, meridian_store: MeridianStore,
    scope: dict[str, str],
) -> None:  # fmt: skip
    old = await promoted(binnacle, "Old rule", scope["system"])
    tdd = await deferred(meridian_store, deps, old, scope)
    newer = await promoted(binnacle, "Newer rule", scope["system"], [old])
    got = await client.get(f"/decisions/{newer}/deferrals")
    assert got.status_code == 200, got.text
    [row] = got.json()
    assert row.pop("deferred_at")
    deferral = row.pop("id")
    assert row.pop("module")["name"] == "Api"
    assert row == {
        "path": "store.py", "line": 88, "difference": "no retry", "reason": "A one-off import.",
        "tdd_id": str(tdd), "work_order": "WO-1", "title": "Import orders",
    }  # fmt: skip
    assert (await client.post(f"/deferrals/{deferral}/close")).status_code == 204
    assert (await client.get(f"/decisions/{newer}/deferrals")).json() == []

    assert (await client.get(f"/decisions/{uuid4()}/deferrals")).status_code == 404
    assert (await client.post(f"/deferrals/{uuid4()}/close")).status_code == 404
    assert (await client.post("/deferrals/x/close")).status_code == 422


async def test_a_changed_decision_is_looked_at_soon(
    deps: AppDeps, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    looks: list[None] = []

    class Development:
        def look_soon(self) -> None:
            looks.append(None)

    class Promoting:
        async def promote(self, decision_id: UUID, *_: object) -> UUID:
            return decision_id

    did = await promoted(binnacle, "Rule", scope["system"])
    app = make_app(replace(deps, development=Development(), promoter=Promoting()))  # type: ignore[arg-type]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        body = {**BOTH, "modules": [scope["module"]]}
        made = await http.post(f"/decisions/{did}/scope", json=body)
        assert made.status_code == 200 and len(looks) == 1
        assert (await http.post(f"/decisions/{did}/scope", json=body)).status_code == 409
        assert len(looks) == 1  # a refusal changes nothing
        url = f"/decisions/{made.json()['decision_id']}/revision"
        change = {**REVISION, **body}
        made = await http.post(url, json=change)
        assert made.status_code == 200 and len(looks) == 2
        assert (await http.post(url, json=change)).status_code == 409 and len(looks) == 2
        url = f"/decisions/{made.json()['decision_id']}/discard"
        assert (await http.post(url, json={"reason": "r"})).status_code == 204
        assert len(looks) == 3
        promotion = {**BOTH, "domain": "architecture"}
        made = await http.post(f"/decisions/{did}/promotion", json=promotion)
        assert made.status_code == 200, made.text
        assert len(looks) == 4
        new = {**REVISION, "outcome": "Use one queue", "everything": True}
        assert (await http.post("/decisions", json=new)).status_code == 200 and len(looks) == 5
        assert (await http.post("/decisions", json=new)).status_code == 409 and len(looks) == 5


async def test_the_scopes_start_with_everything(
    client: httpx.AsyncClient, scope: dict[str, str]
) -> None:
    shown = (await client.get("/decisions/scopes")).json()
    assert [(e["kind"], e["name"]) for e in shown] == [
        ("everything", "everything"),
        ("system", "Shop"),
        ("module", "Api"),
    ]


@pytest.mark.parametrize("route", ["scope", "revision", "promotion"])
async def test_a_request_with_no_readers_field_is_422(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str], route: str
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    body = {k: v for k, v in REVISION.items() if k != "readers"}
    refused = await client.post(f"/decisions/{did}/{route}", json={**body, "everything": True})
    assert refused.status_code == 422
    assert [e["loc"] for e in refused.json()["detail"]] == [["body", "readers"]]
    assert (await client.get(f"/decisions/{did}")).json()["in_force"] is True


async def test_a_scope_change_with_no_readers_is_422(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    refused = await client.post(f"/decisions/{did}/scope", json={"everything": True, "readers": []})
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Select who reads it."


async def test_a_scope_change_to_everything_for_code(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    did = await promoted(binnacle, "Rule", scope["system"])
    done = await client.post(
        f"/decisions/{did}/scope", json={"everything": True, "readers": ["code"]}
    )
    assert done.status_code == 200, done.text
    [made] = await binnacle.get_many([UUID(done.json()["decision_id"])])
    assert [(r.kind, r.identifier) for r in made.refs] == [
        ("everything", "everything"),
        ("work", "code"),
    ]


async def test_the_list_and_the_page_show_the_readers(
    client: httpx.AsyncClient, binnacle: Binnacle, scope: dict[str, str]
) -> None:
    both = await promoted(binnacle, "Both", scope["system"])
    made = await binnacle.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="One",
            reasoning="r",
            source="t",
            refs=[
                Ref(role="subject", kind="everything", identifier="everything"),
                Ref(role="subject", kind="work", identifier="design"),
            ],
            supersedes=[both],
        ),
        operator(),
    )
    [row] = (await client.get("/decisions/all")).json()
    assert (row["readers"], [e["name"] for e in row["applies"]]) == (["design"], ["everything"])
    page = (await client.get(f"/decisions/{made.decision_id}")).json()
    assert page["readers"] == ["design"]
    assert [(r["outcome"], r["readers"]) for r in page["relations"]] == [
        ("Both", ["design", "code"])
    ]
