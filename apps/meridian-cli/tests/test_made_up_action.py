"""One entry is all that a new writing action needs (MERIDIAN-200, DEC-0028): the made-up
action `simplify` is put in the table of actions, and nothing else is told about it. The
settings file, the service, the database and the API are the real ones; only the model is a
fake."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from test_serve import _config_text

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.cli.config import load_config
from meridian.adapters.cli.serve import prepare
from meridian.application.assistants.actions.base import Answer, RunContext, WritingAction
from meridian.application.assistants.actions.table import ACTIONS
from meridian.application.assistants.engine import EngineCapabilities, EngineTurn
from meridian.application.identity import agent
from meridian.application.ports import RunRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocFinding

SECTION = "business-problem"
TEXT = "Orders get lost between the desk and the warehouse."
SHORTER = "Orders get lost."
LONGER = TEXT + " This happens on most days."
NOTE = "Say the problem in fewer words."


class _Simplify(WritingAction):
    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        old = {b.block_id: b.markdown for b in ctx.stored.narrative[SECTION]}
        return await super().check(ctx, answer) + [
            DocFinding(
                code="simplify-longer",
                section=SECTION,
                item=None,
                field=None,
                message="the new text is not shorter",
            )
            for _, changes in answer.suggestions
            for change in changes
            if len(str(change["markdown"])) >= len(old[str(change["block_id"])])
        ]


SIMPLIFY = _Simplify(
    name="simplify",
    agent_type="editor",
    doing="simplifying the text",
    noun="simplification",
    note=lambda: NOTE,
    scope=(SECTION,),
)


@dataclass
class FakeEngine:
    """The engine and its one session: gives `script` in order and keeps each prompt."""

    script: list[EngineTurn] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    tool_limit_reached: bool = False

    async def open_session(self, **_: object) -> "FakeEngine":
        return self

    def capabilities(self, verb: str) -> EngineCapabilities:
        return EngineCapabilities(web_search=None, fetch_url=None)

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        return self.script.pop(0)

    async def close(self) -> None: ...

    async def aclose(self) -> None: ...


@dataclass
class App:
    """A started Meridian with one saved PRD, and `block`, the block of its problem."""

    deps: AppDeps
    engine: FakeEngine
    doc_id: UUID
    block: str

    async def simplify(self, *texts: str) -> RunRow:
        """The `simplify` run on the PRD, ended; the agent answers with each of `texts`."""
        self.engine.script = [
            EngineTurn(
                ok=True,
                structured_output={
                    "suggestions": [
                        {
                            "reason": "fewer words",
                            "changes": [
                                {
                                    "section": SECTION,
                                    "action": "replace",
                                    "block_id": self.block,
                                    "markdown": text,
                                }
                            ],
                        }
                    ],
                    "review_items": [],
                },
                reason=None,
                usage={},
            )
            for text in texts
        ]
        async with self.deps.coordinator.use() as runner:
            run = await runner.start_action(self.doc_id, "simplify")
            await runner.wait_idle()
        return await self.deps.service.get_run(run.id)


@pytest.fixture
async def app(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[App]:
    monkeypatch.setitem(ACTIONS, "simplify", SIMPLIFY)
    path = tmp_path / "meridian.toml"
    limit = "\n[agents.verbs.simplify]\nmax_attempts = 2\n"
    path.write_text(_config_text(test_dsn, tmp_path) + limit, encoding="utf-8")
    engine = FakeEngine()
    async with AsyncExitStack() as stack:
        deps = await prepare(
            load_config(path),
            stack,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            make_engine=lambda _: engine,  # type: ignore[arg-type,return-value]
        )
        service = deps.service
        doc = await service.create_document(
            doc_type="prd",
            title="Orders",
            prefix="ORD",
            brief_problem="p",
            brief_proposal="q",
            actor=deps.operator,
        )
        content = {
            "narrative": {SECTION: [TEXT], "product-description": ["A tracker for orders."]},
            "structured": {
                "personas": [{"name": "Clerk", "description": "Packs orders."}],
                "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0"}],
            },
            "review_items": [],
        }
        draft = await service.submit_draft(doc.id, content, agent())
        await service.save(doc.id, base_seq=None, proposal_id=draft.id, actor=deps.operator)
        latest = (await service.document_view(doc.id)).latest_revision
        assert latest is not None
        [block] = StoredContent.model_validate(latest.content).narrative[SECTION]
        yield App(deps, engine, doc.id, str(block.block_id))


async def test_a_made_up_action_works_from_its_entry_alone(app: App) -> None:
    done = await app.simplify(LONGER, SHORTER)

    assert (done.state, done.attempts) == ("succeeded", 2)
    first, repair = app.engine.prompts
    assert NOTE in first and TEXT in first
    assert "simplify-longer" in repair
    [suggestion] = await app.deps.service.suggestions(app.doc_id)
    assert (suggestion.row.state, suggestion.row.run_id) == ("waiting", done.id)
    assert SHORTER in str(suggestion.row.changes)
    transport = httpx.ASGITransport(app=make_app(app.deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        shown = (await client.get(f"/documents/{app.doc_id}")).json()["run"]
    assert (shown["verb"], shown["doing"], shown["noun"]) == (
        "simplify",
        "simplifying the text",
        "simplification",
    )


async def test_the_settings_file_limits_a_made_up_action(app: App) -> None:
    """The shipped limit is 3 attempts, so the good third answer is never asked for."""
    done = await app.simplify(LONGER, LONGER, SHORTER)
    assert (done.state, done.attempts) == ("failed", 2)
    assert await app.deps.service.suggestions(app.doc_id) == []
