"""The slice-1 REST surface: documents, the suggestion decision, runs (journey §1, §5)."""

import asyncio
import dataclasses
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import PORTAL, FakeEngine, good, nothing

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.api.openapi_dump import dump
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import AgentProfile, EngineSettings, EngineTurn
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.runner import DraftRunner
from meridian.application.identity import agent, operator
from meridian.application.placement.step import PlacementState
from meridian.application.ports import EvidenceCheck, ProposalPending
from meridian.domain.docmodel import ReviewItem

NEW = {
    "title": "Order Tracker",
    "prefix": "ACME",
    "brief_problem": "Customers cannot find late orders.",
    "brief_proposal": "Show every order's state.",
}
OPENAPI_FILE = Path(__file__).parents[2] / "meridian-web" / "openapi.json"


async def create(client: httpx.AsyncClient) -> dict:
    """A new PRD whose research the owner skips at creation: its draft starts at once.
    (`test_research_prd_api.py` covers the path with research first.)"""
    response = await client.post(
        "/documents", json={**NEW, "skip_research": "Not what this test checks."}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def settle(deps: AppDeps) -> None:
    await deps.coordinator.wait_idle()


async def test_create_returns_the_document_and_a_running_run(
    client: httpx.AsyncClient, engine: FakeEngine
) -> None:
    engine.gate = asyncio.Event()
    engine.script = [good()]
    body = await create(client)
    assert body["run"]["state"] == "running"
    assert body["run"]["verb"] == "draft"
    engine.gate.set()


async def test_the_list_shows_state_and_the_running_run(
    client: httpx.AsyncClient, engine: FakeEngine
) -> None:
    engine.gate = asyncio.Event()
    engine.script = [good()]
    created = await create(client)
    (row,) = (await client.get("/documents")).json()
    assert row["id"] == created["document_id"]
    assert row["state"] == "draft"
    assert row["title"] == "Order Tracker"
    assert row["running_run"]["id"] == created["run"]["id"]
    engine.gate.set()


async def test_a_second_draft_while_running_is_409(
    client: httpx.AsyncClient, engine: FakeEngine
) -> None:
    engine.gate = asyncio.Event()
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    response = await client.post(f"/documents/{doc_id}/draft")
    assert response.status_code == 409
    assert response.json() == {"detail": "A run is already working on this document"}
    engine.gate.set()


async def test_accept_while_running_is_409(client: httpx.AsyncClient, engine: FakeEngine) -> None:
    engine.gate = asyncio.Event()
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    response = await client.post(
        f"/documents/{doc_id}/suggestion/accept",
        json={"suggestion_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 409
    engine.gate.set()


async def test_a_finished_run_shows_the_suggestion_and_accept_makes_revision_1(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)

    shown = (await client.get(f"/documents/{doc_id}")).json()
    assert shown["state"] == "draft"
    assert shown["revision"] is None
    assert "Orders get lost." in shown["suggestion"]["markdown"]
    assert shown["run"]["state"] == "succeeded"
    assert shown["document"]["title"] == "Order Tracker"

    accepted = await client.post(
        f"/documents/{doc_id}/suggestion/accept",
        json={"suggestion_id": shown["suggestion"]["id"]},
    )
    assert accepted.status_code == 200
    assert accepted.json() == {"revision_seq": 1}

    after = (await client.get(f"/documents/{doc_id}")).json()
    assert after["suggestion"] is None
    assert after["revision"]["seq"] == 1
    assert "Orders get lost." in after["revision"]["markdown"]


async def test_accepting_a_suggestion_that_is_not_live_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    response = await client.post(
        f"/documents/{doc_id}/suggestion/accept",
        json={"suggestion_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 400


async def test_reject_needs_a_reason(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    response = await client.post(f"/documents/{doc_id}/suggestion/reject", json={"reason": ""})
    assert response.status_code == 400
    assert (await client.get(f"/documents/{doc_id}")).json()["suggestion"] is not None


async def test_reject_with_a_reason_removes_the_suggestion_and_allows_a_retry(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good(), good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    response = await client.post(
        f"/documents/{doc_id}/suggestion/reject", json={"reason": "too vague"}
    )
    assert response.status_code == 204
    assert (await client.get(f"/documents/{doc_id}")).json()["suggestion"] is None

    retry = await client.post(f"/documents/{doc_id}/draft")
    assert retry.status_code == 202
    assert retry.json()["run"]["state"] == "running"


async def test_a_draft_after_a_suggestion_waits_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    assert (await client.post(f"/documents/{doc_id}/draft")).status_code == 400


async def test_unknown_ids_are_404(client: httpx.AsyncClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/documents/{missing}")).status_code == 404
    assert (await client.post(f"/documents/{missing}/draft")).status_code == 404


async def test_a_failed_run_shows_its_reason(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [nothing("model said no")] * 3
    created = await create(client)
    await settle(deps)
    run = (await client.get(f"/documents/{created['document_id']}")).json()["run"]
    assert run["state"] == "failed"
    assert run["reason"] == "model said no"
    assert run["attempts"] == 3
    assert set(run) == {
        "id",
        "verb",
        "state",
        "reason",
        "attempts",
        "started_at",
        "ended_at",
        "result",
        "explain_pending",
        "owner_brief_pending",
        "fix_loop_pending",
        "doing",
        "noun",
        "next_follows",
    }
    assert run["explain_pending"] is False  # only a review with the explain pass waits
    assert run["owner_brief_pending"] is False
    assert run["result"] is None


async def test_a_bad_create_is_400(client: httpx.AsyncClient) -> None:
    response = await client.post("/documents", json={**NEW, "prefix": "bad"})
    assert response.status_code == 400


async def test_cors_allows_only_the_portal(client: httpx.AsyncClient) -> None:
    ok = await client.get("/health", headers={"Origin": PORTAL})
    assert ok.headers["access-control-allow-origin"] == PORTAL
    other = await client.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_the_paths(deps: AppDeps) -> None:
    assert set(make_app(deps).openapi()["paths"]) == {
        "/health",
        "/settings",
        "/prompts/review",
        "/prompts/review/readiness",
        "/prompts/review/improvements",
        "/prompts/review/improvements/{improvement_id}/stop",
        "/prompts/review/improvements/{improvement_id}/approve",
        "/prompts/review/improvements/{improvement_id}/refuse",
        "/prompts/review/version",
        "/telemetry",
        "/telemetry/v1/traces",
        "/telemetry/v1/logs",
        "/projects",
        "/projects/{project_id}",
        "/projects/{project_id}/system",
        "/projects/{project_id}/needs",
        "/projects/{project_id}/needs/{needs_id}",
        "/projects/{project_id}/mark",
        "/projects/{project_id}/reopen",
        "/documents",
        "/documents/{document_id}",
        "/documents/{document_id}/suggestion/accept",
        "/documents/{document_id}/suggestion/reject",
        "/documents/{document_id}/draft",
        "/documents/{document_id}/blocks/{block_id}",
        "/documents/{document_id}/revise",
        "/documents/{document_id}/child",
        "/documents/{document_id}/describe",
        "/documents/{document_id}/research",
        "/documents/{document_id}/research/skip",
        "/documents/{document_id}/research/choice",
        "/documents/{document_id}/options",
        "/documents/{document_id}/design",
        "/documents/{document_id}/design-details",
        "/documents/{document_id}/low-level-design",
        "/documents/{document_id}/plan",
        "/documents/{document_id}/integration-plan",
        "/documents/{document_id}/system-review",
        "/documents/{document_id}/components",
        "/documents/{document_id}/placement",
        "/documents/{document_id}/placement/try",
        "/documents/{document_id}/queue",
        "/documents/{document_id}/queue/preview",
        "/documents/{document_id}/queue/move",
        "/documents/{document_id}/queue/tier",
        "/documents/{document_id}/decisions",
        "/decisions/waiting",
        "/decisions/scopes",
        "/decisions/all",
        "/decisions",
        "/decisions/unpinned",
        "/decisions/unpinned/propose",
        "/decisions/{decision_id}",
        "/decisions/{decision_id}/targets",
        "/decisions/{decision_id}/promotion",
        "/decisions/{decision_id}/scope",
        "/decisions/{decision_id}/revision",
        "/decisions/{decision_id}/discard",
        "/decisions/{decision_id}/deferrals",
        "/deferrals/{deferral_id}/close",
        "/decisions/{decision_id}/decline",
        "/documents/{document_id}/review",
        "/documents/{document_id}/ratify",
        "/documents/{document_id}/extract",
        "/documents/{document_id}/features/{feature_id}/details",
        "/documents/{document_id}/sections/{section_id}/items",
        "/suggestions/{suggestion_id}/accept",
        "/suggestions/{suggestion_id}/reject",
        "/items/{item_id}/accept",
        "/items/{item_id}/reject",
        "/items/{item_id}/defer",
        "/items/{item_id}/overrule",
        "/items/{item_id}/reply",
        "/items/{item_id}/suggest",
        "/items/{item_id}/close",
        "/documents/{document_id}/blocks/{block_id}/comments",
        "/systems",
        "/systems/{system_id}",
        "/systems/{system_id}/confirm",
        "/systems/{system_id}/modules",
        "/systems/{system_id}/modules/{module_id}",
        "/repos",
        "/repos/scan",
        "/repos/{repo_id}",
        "/repos/{repo_id}/check",
        "/repos/{repo_id}/documents/{doc_id}",
        "/review-quality",
        "/review-quality/{appraisal_id}/correction",
        "/domains",
        "/domains/proposals/{proposal_id}/approve",
        "/domains/proposals/{proposal_id}/use-existing",
        "/domains/{name}",
        "/modules",
        "/modules/{module_id}",
        "/modules/{module_id}/confirm",
        "/modules/{module_id}/ignore",
        "/modules/{module_id}/retire",
        "/modules/{module_id}/link",
        "/modules/{module_id}/repo",
        "/documents/{document_id}/tickets",
        "/documents/{document_id}/development",
        "/documents/{document_id}/development/start",
        "/documents/{document_id}/development/pause",
        "/documents/{document_id}/development/resume",
        "/documents/{document_id}/development/runs/{run_id}/again",
        "/documents/{document_id}/development/start-checks/{check_id}/again",
        "/documents/{document_id}/development/start-checks/{check_id}/skip",
        "/documents/{document_id}/development/work/{work_order}",
        "/documents/{document_id}/development/work/{work_order}/merge",
        "/documents/{document_id}/development/work/{work_order}/note",
        "/documents/{document_id}/development/work/{work_order}/retry",
        "/documents/{document_id}/development/work/{work_order}/problems/{finding_id}/ticket",
        "/documents/{document_id}/development/work/{work_order}/problems/{finding_id}/drop",
        "/documents/{document_id}/development/work/{work_order}/close",
        "/documents/{document_id}/development/work/{work_order}/decisions/check",
        "/documents/{document_id}/development/work/{work_order}/decisions/{finding_id}/send-back",
        "/documents/{document_id}/development/work/{work_order}/decisions/{finding_id}/defer",
    }


@pytest.mark.parametrize("fails", [False, True])
async def test_ratify_starts_an_appraisal(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    meridian_store: MeridianStore,
    fails: bool,
) -> None:
    """The answer does not wait for it, and is the same when it, or the decisions run, fails."""
    from test_slice2 import ready, turn  # it imports this module

    doc_id = await ready(client, engine, deps)
    nothing_new = {"new_items": [], "replies": [], "answered": [], "judgements": []}
    engine.script = [turn(nothing_new)]
    assert (await client.post(f"/documents/{doc_id}/review")).status_code == 202
    await settle(deps)
    [item] = await deps.service.raise_items(
        UUID(doc_id),
        [ReviewItem.model_validate({
            "kind": "question", "rating": "advisory", "section": "goals", "note": "Who?",
            "session": "s-draft",
        })],
        agent(),
    )  # fmt: skip
    judged = {"n": 1, "topic": "T.", "reason": "R.", "quote": "", "need": "decision",
              "document": "prd", "form": "good", "sure": True}  # fmt: skip
    engine.gate = asyncio.Event()
    engine.verbs.clear()
    engine.script = (
        [nothing(), nothing()]
        if fails
        else [turn({"items": [judged], "not_asked": [], "later_text": []})]
    )

    class Inner:  # the fake does not take the two values of a coding run
        async def open_session(self, *, workspace: None, profile: None, **given: Any) -> Any:
            return await engine.open_session(**given)

    sessions = RecordedEngine(
        Inner(),  # type: ignore[arg-type]
        EngineSettings(Path("scratch"), {"default": AgentProfile("claude", "m")}),
        meridian_store,
        deps.declaration.version,
    )
    runner = DraftRunner(deps.service, deps.declaration, sessions, appraisals=meridian_store)

    async def no_decisions(_: UUID) -> None:
        raise RuntimeError("the decisions run did not start")

    runner.start_decisions = no_decisions  # type: ignore[method-assign]

    async def close() -> None: ...

    deps.coordinator.swap(runner, close)

    done = await client.post(f"/documents/{doc_id}/ratify", json={"revision_seq": 1})
    assert done.status_code == 200, done.text
    assert done.json().keys() == {"ratification_id", "decisions_run_id"}
    assert await meridian_store.appraisals([UUID(doc_id)]) == []  # it works, held at the gate
    engine.gate.set()
    await settle(deps)
    assert engine.verbs == ["appraise"]
    rows = await meridian_store.appraisals([UUID(doc_id)])
    assert [r.thread_id for r in rows] == ([] if fails else [item.id])
    if not fails:
        session = (await meridian_store.sessions_by_id([rows[0].session_id]))[rows[0].session_id]
        assert (session.verb, session.run_id) == ("appraise", None)


async def test_a_refused_ratify_starts_no_appraisal(
    client: httpx.AsyncClient, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[UUID] = []
    monkeypatch.setattr(deps.coordinator, "appraise", started.append)
    doc = await deps.service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    refused = await client.post(f"/documents/{doc.id}/ratify", json={"revision_seq": 1})
    assert refused.status_code == 409, refused.text
    assert started == []


def test_the_openapi_file_is_fresh(deps: AppDeps) -> None:
    on_disk = OPENAPI_FILE.read_text() if OPENAPI_FILE.exists() else ""
    assert on_disk == dump(), "apps/meridian-web/openapi.json is stale: run openapi_dump"
    json.loads(on_disk)


async def test_non_ascii_text_round_trips_exactly(client: httpx.AsyncClient) -> None:
    text = "“Café” users can't find 検索 results"
    body = {"title": text, "prefix": "ACME", "brief_problem": text, "brief_proposal": text}
    created = await client.post("/documents", json=body)
    assert created.status_code == 201, created.text
    shown = (await client.get(f"/documents/{created.json()['document_id']}")).json()["document"]
    assert (shown["title"], shown["brief_problem"], shown["brief_proposal"]) == (text, text, text)


async def test_proposal_pending_is_409() -> None:
    """No route can reach `ProposalPending` (accept always names the proposal), so the
    mapping is tested with a service that raises it."""
    from unittest.mock import AsyncMock, MagicMock

    service = MagicMock()
    service.runs_for = AsyncMock(return_value=[])
    service.document_view = AsyncMock(return_value=MagicMock(latest_revision=None))
    service.save = AsyncMock(side_effect=ProposalPending())
    deps = AppDeps(service, MagicMock(), MagicMock(), MagicMock(), PORTAL, MagicMock())
    transport = httpx.ASGITransport(app=make_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/documents/00000000-0000-0000-0000-000000000000/suggestion/accept",
            json={"suggestion_id": "00000000-0000-0000-0000-000000000000"},
        )
    assert response.status_code == 409
    assert response.json() == {"detail": "A suggestion is waiting; accept or reject it first."}


async def _get_with(error: Exception) -> httpx.Response:
    from unittest.mock import AsyncMock, MagicMock

    service = MagicMock()
    service.runs_for = AsyncMock(return_value=[])
    service.document_view = AsyncMock(side_effect=error)
    deps = AppDeps(service, MagicMock(), MagicMock(), MagicMock(), PORTAL, MagicMock())
    transport = httpx.ASGITransport(app=make_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        return await http.get(
            "/documents/00000000-0000-0000-0000-000000000000", headers={"origin": PORTAL}
        )


async def test_an_unexpected_error_is_a_500_the_portal_can_read() -> None:
    response = await _get_with(RuntimeError("the pool is closed"))
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == PORTAL
    assert "log" in response.json()["detail"]


async def test_a_binnacle_refusal_is_a_409() -> None:
    from binnacle_core import ItemAlreadyResolved

    response = await _get_with(ItemAlreadyResolved("item 7 is already resolved"))
    assert response.status_code == 409
    assert response.json() == {"detail": "item 7 is already resolved"}


async def test_an_unknown_binnacle_decision_is_a_404() -> None:
    from binnacle_core import DecisionNotFound

    assert (await _get_with(DecisionNotFound("no such decision"))).status_code == 404


@pytest.mark.parametrize(
    ("verb", "doing", "noun", "follows"),
    [
        ("lookup", "looking up a fact", "lookup", False),
        ("builder", "listing what a builder would have to guess", "builder pass", True),
    ],
)
async def test_a_run_gives_the_words_of_its_action(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    verb: str,
    doing: str,
    noun: str,
    follows: bool,
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    await deps.service.start_run(UUID(doc_id), verb, None)
    run = (await client.get(f"/documents/{doc_id}")).json()["run"]
    assert (run["state"], run["doing"], run["noun"], run["next_follows"]) == (
        "running",
        doing,
        noun,
        follows,
    )


async def test_the_read_gives_the_latest_review_runs_evidence_summary(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    shown = (await client.get(f"/documents/{doc_id}")).json()
    assert shown["evidence_summary"] is None
    await client.post(
        f"/documents/{doc_id}/suggestion/accept", json={"suggestion_id": shown["suggestion"]["id"]}
    )
    service = deps.service
    document_id = UUID(doc_id)
    revision = (await service.document_view(document_id)).latest_revision
    assert revision is not None

    async def review() -> UUID:
        await service.request_review(document_id, operator())
        output = {"new_items": [], "replies": [], "answered": [], "judgements": []}
        engine.script = [EngineTurn(ok=True, structured_output=output, reason=None, usage={})]
        run = await deps.coordinator.start_review(document_id)
        await settle(deps)
        return run.id

    run_id = await review()

    def row(evidence: str, result: str, commit: str = "c3d4e5f") -> EvidenceCheck:
        return EvidenceCheck(
            uuid4(), document_id, revision.id, run_id, evidence, "git", "h/o/r", "abc1234",
            "a.py", None, None, commit, result,
        )  # fmt: skip

    await service.evidence.insert_evidence_checks(
        [row("a", "current"), row("b", "verified"), row("c", "changed-true")]
    )
    summary = (await client.get(f"/documents/{doc_id}")).json()["evidence_summary"]
    assert summary.pop("checked_at")
    assert summary == {
        "commit": "c3d4e5f", "sources": 1, "verified": 1, "current": 1, "changed_true": 1,
        "findings": 0,
    }  # fmt: skip
    await service.evidence.insert_evidence_checks([row("d", "finding", "9e8d7c6")])
    summary = (await client.get(f"/documents/{doc_id}")).json()["evidence_summary"]
    assert (summary["commit"], summary["sources"], summary["findings"]) == (None, 2, 1)
    await review()  # a newer review that checked no evidence
    assert (await client.get(f"/documents/{doc_id}")).json()["evidence_summary"] is None


async def test_review_full_writes_a_full_request(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    shown = (await client.get(f"/documents/{doc_id}")).json()
    await client.post(
        f"/documents/{doc_id}/suggestion/accept", json={"suggestion_id": shown["suggestion"]["id"]}
    )
    document_id = UUID(doc_id)
    output = {"new_items": [], "replies": [], "answered": [], "judgements": []}

    async def review(body: dict | None) -> object:
        engine.script = [EngineTurn(ok=True, structured_output=output, reason=None, usage={})]
        started = await client.post(f"/documents/{doc_id}/review", json=body)
        assert started.status_code == 202, started.text
        await settle(deps)
        run = await deps.service.get_run(UUID(started.json()["run"]["id"]))
        assert run.usage is not None and run.usage["new_blocking"] == 0
        return run.usage["review_scope"]

    assert await review(None) == "full"  # the first review is full
    assert await review(None) == "narrow"  # after a clean full review
    shown_run = (await client.get(f"/documents/{doc_id}")).json()["run"]
    assert shown_run["result"] == (
        "Narrow re-check: 0 blocking; 0 advisory listed (not required for Ratify)"
    )
    assert await review({"full": True}) == "full"  # the owner asked for it
    reasons = [r.reason for r in await deps.service.review_requests(document_id)]
    assert reasons.count("full") == 1


@dataclass
class FakePlacement:
    waiting: bool = True

    async def state(self, document_id: UUID) -> PlacementState:
        if self.waiting:
            return PlacementState("waiting", "Systems is down", 0)
        return PlacementState("done", None, 2)

    async def try_now(self, document_id: UUID) -> PlacementState:
        self.waiting = False
        return await self.state(document_id)


async def test_the_placement_state_of_a_document(deps: AppDeps) -> None:
    app = make_app(dataclasses.replace(deps, placement=FakePlacement()))  # type: ignore[arg-type]
    doc = await deps.service.create_document(doc_type="prd", actor=deps.operator, **NEW)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        got = await http.get(f"/documents/{doc.id}/placement")
        assert (got.status_code, got.json()) == (
            200,
            {"state": "waiting", "error": "Systems is down", "entries": 0},
        )
        tried = await http.post(f"/documents/{doc.id}/placement/try")
        assert tried.json() == {"state": "done", "error": None, "entries": 2}
        missing = uuid4()
        assert (await http.get(f"/documents/{missing}/placement")).status_code == 404
        assert (await http.post(f"/documents/{missing}/placement/try")).status_code == 404
