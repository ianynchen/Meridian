"""The PRD draft runner against the real scratch store, with a scripted fake engine
(journey §2: the repair loop, the outcome rules and the run lock)."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import runner as runner_module
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import (
    EngineCapabilities,
    EngineTool,
    EngineTurn,
    WebScope,
)
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import RunInProgress

BRIEF_PROBLEM = "“Café” users can't find which orders are late — 50% of complaints."
BRIEF_PROPOSAL = "Show every order's state; flag the late ones <before> they're due."


def payload(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": [],
    }
    return {**base, **over}


#: Two goals with one label: the checks refuse it with `id-duplicate`.
BAD = payload(
    structured={
        "personas": [{"name": "Clerk", "description": "Packs orders."}],
        "goals": [
            {"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"},
            {"label": "G1", "outcome": "Fast packing", "success_metric": "under 1 h"},
        ],
    }
)


def good(usage: dict[str, object] | None = None) -> EngineTurn:
    return EngineTurn(ok=True, structured_output=payload(), reason=None, usage=usage or {})


def bad(usage: dict[str, object] | None = None) -> EngineTurn:
    return EngineTurn(ok=True, structured_output=BAD, reason=None, usage=usage or {})


def nothing(reason: str = "no structured output") -> EngineTurn:
    return EngineTurn(ok=False, structured_output=None, reason=reason, usage={})


@dataclass
class FakeSession:
    script: list[Any]
    gate: asyncio.Event | None
    turning: asyncio.Event
    prompts: list[str] = field(default_factory=list)
    closed: bool = False
    tools: Sequence[EngineTool] = ()
    tool_limit_reached: bool = False
    web_calls_result: list[str] = field(default_factory=list)

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        self.turning.set()
        if self.gate is not None:
            await self.gate.wait()
        step = self.script.pop(0)
        if callable(step):  # a step that acts in the session (calls a tool) first
            step = await step(self)
        if isinstance(step, Exception):
            raise step
        return step

    async def web_calls(self) -> list[str]:
        return self.web_calls_result

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeEngine:
    """Plays `script` in order across every session it opens; `gate`, when given, holds
    each turn until it is set. `turning` is set once a turn has begun."""

    script: list[Any]
    gate: asyncio.Event | None = None
    turning: asyncio.Event = field(default_factory=asyncio.Event)
    sessions: list[tuple[str, str, dict[str, object], FakeSession]] = field(default_factory=list)
    verbs: list[str | None] = field(default_factory=list)
    webs: list[WebScope | None] = field(default_factory=list)
    caps: EngineCapabilities = field(
        default_factory=lambda: EngineCapabilities(web_search=None, fetch_url=None)
    )
    web_calls: list[str] = field(default_factory=list)

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
        verb: str | None = None,
        web: WebScope | None = None,
    ) -> FakeSession:
        self.verbs.append(verb)
        self.webs.append(web)
        session = FakeSession(
            self.script, self.gate, self.turning, tools=tools, web_calls_result=self.web_calls
        )
        self.sessions.append((session_id, system_prompt, output_schema, session))
        return session

    def capabilities(self, verb: str) -> EngineCapabilities:
        return self.caps


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def prompts_used(service: AuthoringService, run_id: UUID) -> set[str]:
    """The prompt files that the saved run `run_id` records (`usage["prompts"]`)."""
    used = ((await service.get_run(run_id)).usage or {}).get("prompts", {})
    assert isinstance(used, dict)
    return set(used)


def tokens(usage: dict[str, object] | None) -> dict[str, object]:
    """`usage` without the prompt record and the log of failed attempts."""
    return {k: v for k, v in (usage or {}).items() if k not in ("prompts", "attempt_log")}


def runner(
    service: AuthoringService, engine: FakeEngine, limits: dict[str, Limits] | None = None
) -> DraftRunner:
    return DraftRunner(
        service, load_declaration(), engine, settings=RunnerSettings(limits=limits or {})
    )


async def ready_prd(service: AuthoringService) -> UUID:
    """A new PRD whose research the owner skipped: its draft can start (research.md §4.7)."""
    doc_id = await new_prd(service)
    await service.research.skip_research(doc_id, "Not what this test checks.", operator())
    return doc_id


async def new_prd(service: AuthoringService) -> UUID:
    doc = await service.create_document(
        doc_type="prd",
        title="Order “Tracker”",
        prefix="ACME",
        brief_problem=BRIEF_PROBLEM,
        brief_proposal=BRIEF_PROPOSAL,
        actor=operator(),
    )
    return doc.id


async def test_a_good_first_turn_stores_one_suggestion(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([good({"input_tokens": 10, "output_tokens": 5})])
    drafts = runner(service, engine)
    run = await service.start_run(doc_id, "draft", None)

    done = await drafts.run_prd_draft(run)

    assert done.state == "succeeded"
    assert done.attempts == 1
    assert tokens(done.usage) == {"input_tokens": 10, "output_tokens": 5}
    view = await service.document_view(doc_id)
    assert view.live_proposal is not None
    assert view.live_proposal.authored_by == agent().as_str()
    ((session_id, system, schema, session),) = engine.sessions
    assert session_id == str(run.id)
    assert engine.verbs == ["draft"]
    assert "complete PRD" in system
    assert schema["type"] == "object"
    (prompt,) = session.prompts
    assert BRIEF_PROBLEM in prompt
    assert BRIEF_PROPOSAL in prompt
    assert "Order “Tracker”" in prompt
    assert session.closed


async def test_findings_go_back_in_the_same_session(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([bad({"input_tokens": 10}), good({"input_tokens": 7, "cost": 0.5})])
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine).run_prd_draft(run)

    assert done.state == "succeeded"
    assert done.attempts == 2
    assert tokens(done.usage) == {"input_tokens": 17, "cost": 0.5}
    log = (done.usage or {})["attempt_log"]  # the repaired attempt is recorded
    assert [(e["attempt"], e["outcome"]) for e in log] == [(1, "checks-failed")]
    ((_, _, _, session),) = engine.sessions
    assert len(session.prompts) == 2
    assert "id-duplicate" in session.prompts[1]
    assert session.prompts[1].endswith("Return the whole corrected document.")


async def test_no_structured_output_counts_as_an_attempt(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([nothing(), good()])
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine).run_prd_draft(run)

    assert done.state == "succeeded"
    assert done.attempts == 2
    ((_, _, _, session),) = engine.sessions
    assert "no structured output" in session.prompts[1]
    assert "Return the whole document" in session.prompts[1]


async def test_a_run_without_tools_has_the_time_cap(
    service: AuthoringService, monkeypatch: pytest.MonkeyPatch
):
    delays: list[float | None] = []
    timeout = asyncio.timeout
    monkeypatch.setattr(
        runner_module.asyncio, "timeout", lambda delay: (delays.append(delay), timeout(delay))[1]
    )
    for limits, expected in ((None, 1800.0), ({"draft": Limits(time_cap_seconds=None)}, None)):
        doc_id = await new_prd(service)
        run = await service.start_run(doc_id, "draft", None)
        await runner(service, FakeEngine([good()]), limits).run_prd_draft(run)
        assert delays[-1] == expected


async def test_a_cancel_while_a_lost_session_closes_still_closes_the_new_one(
    service: AuthoringService,
):
    closing = asyncio.Event()

    async def lost(session: FakeSession) -> EngineTurn:
        async def close() -> None:
            first, session.closed = not session.closed, True
            closing.set()
            if first:
                await asyncio.Event().wait()

        session.close = close  # type: ignore[method-assign]
        return EngineTurn(False, None, "API refusal", {}, session_lost=True)

    engine = FakeEngine([lost, good()])
    run = await service.start_run(await new_prd(service), "draft", None)
    task = asyncio.create_task(runner(service, engine).run_prd_draft(run))
    await closing.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert [s.closed for *_, s in engine.sessions] == [True, True]


async def test_no_attempt_limit_repairs_until_the_turn_passes(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([bad(), nothing(), bad(), nothing(), bad(), good()])  # 5 bad turns
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine, {"draft": Limits(max_attempts=None)}).run_prd_draft(run)

    assert (done.state, done.attempts) == ("succeeded", 6)


async def test_a_set_attempt_limit_replaces_the_default(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([bad(), bad(), bad(), bad(), good()])
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine, {"draft": Limits(max_attempts=5)}).run_prd_draft(run)

    assert (done.state, done.attempts) == ("succeeded", 5)


async def test_three_failures_fail_the_run_and_store_nothing(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([bad(), nothing(), bad()])
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine).run_prd_draft(run)

    assert done.state == "failed"
    assert done.attempts == 3
    assert done.reason is not None
    assert done.reason.startswith("The draft failed after 3 attempts. Last problem: ")
    assert (await service.document_view(doc_id)).live_proposal is None
    ((_, _, _, session),) = engine.sessions
    assert len(session.prompts) == 3
    assert session.closed
    again = await service.start_run(doc_id, "draft", None)
    assert again.state == "running"


async def test_the_last_turn_reason_is_the_failure_reason(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([bad(), bad(), nothing("turn ended early: max_tokens")])
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine).run_prd_draft(run)

    assert done.state == "failed"
    assert done.reason == "turn ended early: max_tokens"


async def test_an_engine_error_fails_the_run_and_closes_the_session(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([RuntimeError("the CLI went away")])
    run = await service.start_run(doc_id, "draft", None)

    done = await runner(service, engine).run_prd_draft(run)

    assert done.state == "failed"
    assert done.reason == "RuntimeError: the CLI went away"
    ((_, _, _, session),) = engine.sessions
    assert session.closed
    assert (await service.document_view(doc_id)).live_proposal is None


async def test_a_run_failed_at_restart_stores_nothing_and_keeps_its_reason(
    service: AuthoringService, caplog: pytest.LogCaptureFixture
):
    """`serve` failed the run while the agent worked: the late result is not stored. The
    race is expected, so it is a warning, not an error."""
    doc_id = await ready_prd(service)
    gate = asyncio.Event()
    engine = FakeEngine([good()], gate)
    drafts = runner(service, engine)
    run = await drafts.start_prd_draft(doc_id)
    await engine.turning.wait()
    await service.fail_running_runs("Meridian restarted")

    gate.set()
    with caplog.at_level(logging.INFO, logger="meridian.application.assistants.sessions"):
        await drafts.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert done.reason == "Meridian restarted"
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert str(run.id) in caplog.records[0].getMessage()
    assert (await service.document_view(doc_id)).live_proposal is None


async def test_a_second_start_while_running_is_refused(service: AuthoringService):
    doc_id = await ready_prd(service)
    gate = asyncio.Event()
    engine = FakeEngine([good()], gate)
    drafts = runner(service, engine)

    first = await drafts.start_prd_draft(doc_id)
    assert first.state == "running"
    with pytest.raises(RunInProgress):
        await drafts.start_prd_draft(doc_id)

    gate.set()
    await drafts.wait_idle()
    assert (await service.get_run(first.id)).state == "succeeded"
    assert [r.id for r in await service.runs_for(doc_id) if r.verb == "draft"] == [first.id]


async def test_draft_refused_when_a_revision_exists(service: AuthoringService):
    doc_id = await new_prd(service)
    proposal = await service.submit_draft(doc_id, payload(), agent())
    await service.save(doc_id, base_seq=None, proposal_id=proposal.id, actor=operator())
    drafts = runner(service, FakeEngine([good()]))

    with pytest.raises(ValueError, match="revision"):
        await drafts.start_prd_draft(doc_id)
    assert await service.runs_for(doc_id) == []


async def test_draft_refused_while_a_suggestion_waits(service: AuthoringService):
    doc_id = await new_prd(service)
    await service.submit_draft(doc_id, payload(), agent())
    drafts = runner(service, FakeEngine([good()]))

    with pytest.raises(ValueError, match="suggestion"):
        await drafts.start_prd_draft(doc_id)
    assert await service.runs_for(doc_id) == []


async def test_wait_idle_returns_when_a_finished_task_has_not_yet_left_the_set(
    service: AuthoringService,
) -> None:
    """`gather` of finished tasks completes without yielding, so a wait that loops on
    the set must yield itself or the discard callback never runs (a busy loop)."""
    drafts = runner(service, FakeEngine([]))

    async def nothing() -> None:
        return None

    task = asyncio.ensure_future(nothing())
    await task
    drafts._tasks.add(task)  # type: ignore[arg-type]
    task.add_done_callback(drafts._tasks.discard)

    await drafts.wait_idle()

    assert not drafts._tasks


async def test_the_end_of_a_run_is_logged_with_its_ids_in_the_message(
    service: AuthoringService, caplog: pytest.LogCaptureFixture
):
    doc_id = await new_prd(service)
    run = await service.start_run(doc_id, "draft", None)

    with caplog.at_level(logging.INFO, logger="meridian.application.assistants.sessions"):
        await runner(service, FakeEngine([good()])).run_prd_draft(run)

    (record,) = caplog.records
    message = record.getMessage()
    assert str(run.id) in message
    assert str(doc_id) in message
    assert "state=succeeded" in message


async def test_the_write_verbs_read_the_drafting_criteria(service: AuthoringService):
    drafts = runner(service, FakeEngine([]))
    system = drafts._short_runs._draft.system
    assert "- goals-fit:" in system and "  - security:" in system
    assert "- testable:" in drafts._sessions.verb("revise", "frd").system


async def test_a_run_records_each_prompt_file_it_used_repair_included(service: AuthoringService):
    doc_id = await ready_prd(service)
    drafts = runner(service, FakeEngine([bad(), good()]))
    run = await drafts.start_prd_draft(doc_id)
    await drafts.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert await prompts_used(service, run.id) == {
        "ste.md", "prd-draft-system.md", "prd-draft.md", "repair.md"
    }  # fmt: skip


async def test_a_failed_run_records_each_prompt_file_it_used(service: AuthoringService):
    doc_id = await ready_prd(service)
    drafts = runner(service, FakeEngine([nothing()] * 3))
    run = await drafts.start_prd_draft(doc_id)
    await drafts.wait_idle()
    assert (await service.get_run(run.id)).state == "failed"
    assert await prompts_used(service, run.id) == {
        "ste.md", "prd-draft-system.md", "prd-draft.md", "retry.md"
    }  # fmt: skip


async def test_a_retry_after_a_lost_turn_resends_the_first_prompt(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([nothing(), good()])
    run = await service.start_run(doc_id, "draft", None)

    await runner(service, engine).run_prd_draft(run)

    ((_, _, _, session),) = engine.sessions
    first, second = session.prompts
    assert second.startswith("Your last turn produced no usable document")
    assert second.endswith("\n\n" + first)


async def test_a_repair_turn_does_not_resend_the_first_prompt(service: AuthoringService):
    doc_id = await new_prd(service)
    engine = FakeEngine([bad(), good()])
    run = await service.start_run(doc_id, "draft", None)

    await runner(service, engine).run_prd_draft(run)

    ((_, _, _, session),) = engine.sessions
    first, second = session.prompts
    assert first not in second


async def test_each_failed_turn_is_logged_with_run_attempt_kind_and_reason(
    service: AuthoringService, caplog: pytest.LogCaptureFixture
):
    doc_id = await new_prd(service)
    run = await service.start_run(doc_id, "draft", None)

    with caplog.at_level(logging.WARNING, logger="meridian.application.assistants.sessions"):
        await runner(
            service, FakeEngine([nothing("cut at max_tokens"), bad(), good()])
        ).run_prd_draft(run)

    lost, checks = [r.getMessage() for r in caplog.records if "turn failed" in r.getMessage()]
    assert str(run.id) in lost
    assert "attempt=1 kind=no-output" in lost
    assert "cut at max_tokens" in lost
    assert "attempt=2 kind=checks-failed" in checks
    assert "id-duplicate" in checks
