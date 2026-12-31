"""One replay of a review (MERIDIAN-259): the real review, on a copy in a scratch schema."""

import asyncio
import logging
import os
import traceback
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from dsn_guard import require_test_dsn
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import PoolTimeout
from test_draft_runner import FakeEngine, FakeSession, nothing
from test_review_runner import review
from test_revise_runner import saved_prd, turn

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import (
    DEFAULT_PROFILE,
    AgentEngine,
    AgentProfile,
    EngineCapabilities,
    EngineSettings,
)
from meridian.application.assistants.prompts import REVIEW_PARTS, part_texts, review_system
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.run_scope import marked_runs
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import ReviewCase, control_cases
from meridian.application.improvement.replay import (
    ReplayFailed,
    ReviewReplay,
    check_copy,
)
from meridian.application.ports import AgentSessionStore
from meridian.domain.authoring import StoredContent

TEXTS = {**part_texts(REVIEW_PARTS), "review-find.md": "Look for the blue bicycle."}
FINDING = {"kind": "finding", "rating": "blocking", "section": "business-problem", "item": None,
           "note": "It does not say who loses orders.", "class": "missing",
           "quote": "Clerks cannot see which customer orders are late."}  # fmt: skip
#: The item is on no block of the document, so the check of the review refuses the answer.
WRONG = review(new_items=[{**FINDING, "item": "GOAL-ACME-999"}])


class SlowSession(FakeSession):
    """Its close needs the event loop some times, as a real one does."""

    async def close(self) -> None:
        await asyncio.sleep(0.05)
        await super().close()


@dataclass
class Engine(FakeEngine):
    """The scripted engine; it keeps the options of each session and the scratch stores."""

    options: list[dict[str, Any]] = field(default_factory=list)
    stores: list[Any] = field(default_factory=list)

    async def open_session(self, *, workspace: Any = None, profile: Any = None, **options: Any):
        self.options.append(options)
        await super().open_session(**options)
        *head, plain = self.sessions[-1]
        slow = SlowSession(plain.script, plain.gate, plain.turning)
        self.sessions[-1] = (*head, slow)  # type: ignore[assignment]
        return slow

    async def aclose(self) -> None: ...

    def on(self, store: AgentSessionStore) -> AgentEngine:
        self.stores.append(store)
        profiles = {DEFAULT_PROFILE: AgentProfile("claude", "a-model")}
        settings = EngineSettings(scratch_dir=Path("unused"), profiles=profiles)
        return RecordedEngine(self, settings, store, load_declaration().version)


def dsn() -> str:
    return require_test_dsn(os.environ["MERIDIAN_TEST_DSN"])


def replay(engine: Engine, settings: RunnerSettings | None = None) -> ReviewReplay:
    return ReviewReplay(
        ScratchSchemas(dsn()), engine.on, load_declaration(), settings or RunnerSettings()
    )


def case(name: str = "order-tracker") -> ReviewCase:
    return next(c for c in control_cases() if c.name == name)


def attempts(count: int) -> RunnerSettings:
    return RunnerSettings(limits={"review": Limits(max_attempts=count)})


async def schemas(at: str) -> set[str]:
    async with await psycopg.AsyncConnection.connect(at) as conn:
        rows = await (await conn.execute("SELECT nspname FROM pg_namespace")).fetchall()
    return {str(name) for (name,) in rows}


async def gone(engine: Engine) -> bool:
    """The replay had a schema, and it is not there now."""
    (store,) = engine.stores
    return store.schema_name not in await schemas(dsn())


async def rows_of(schema: str) -> dict[str, int]:
    async with await psycopg.AsyncConnection.connect(dsn()) as conn:
        tables = await (
            await conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = %s"
                " AND table_type = 'BASE TABLE'",
                (schema,),
            )
        ).fetchall()
        counts = {}
        for (table,) in tables:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table))
            row = await (await conn.execute(query)).fetchone()
            assert row is not None
            counts[str(table)] = int(row[0])
    return counts


@pytest.fixture(autouse=True)
def database(meridian_store: MeridianStore) -> None:
    """Each test needs the test database, or it skips."""


async def test_a_replay_reviews_the_copy_with_the_texts_under_test():
    engine = Engine([turn(review(new_items=[FINDING]))])
    async with replay(engine).run(case(), TEXTS) as done:
        (options,) = engine.options
        assert "Look for the blue bicycle." in options["system_prompt"]
        assert (options["verb"], done.run.state, done.refused) == ("review", "succeeded", False)
        assert done.run.usage is not None and done.run.usage["review_scope"] == "full"
        (item,) = await done.store.threads(done.document_id)
        assert (item.kind, item.class_) == ("finding", "missing")
        assert [m.body for m in await done.service.thread_messages(done.document_id)] == [
            FINDING["note"]
        ]
        (session,) = await done.store.agent_sessions(done.run.id)
        assert session.outcome == "answered"
        # what the block does after the review has the prompts of every day
        assert "Look for the blue bicycle." not in review_system()


async def test_a_replay_of_an_frd_reads_its_ratified_prd():
    engine = Engine([turn(review())])
    async with replay(engine).run(case("import-frd"), TEXTS) as done:
        frd = await done.service.document(done.document_id)
        assert (frd.doc_type, frd.brief_problem) == ("frd", None)
        assert frd.parent_id is not None
        assert await done.service.latest_ratified(frd.parent_id)
        assert not await done.service.latest_ratified(frd.id)
        latest = await done.store.latest_revision(frd.id)
        assert latest is not None
        (link,) = StoredContent.model_validate(latest.content).structured["parent-prd-link"]
        assert link["prd"] == str(frd.parent_id)
        assert "GOAL-PRI-002" in engine.sessions[0][3].prompts[0]


@pytest.mark.parametrize("name", ["import-tdd", "shift-swap-tdd"])
async def test_a_replay_of_a_tdd_reads_its_ratified_frd_and_prd(name: str):
    found = case(name)
    structured = StoredContent.model_validate(found.documents[-1].content).structured
    # a full review of a TDD answers each coherence group: its components, contracts and choice
    coherence = [
        {"group": group, "result": "ok", "note": "One line."}
        for group in [i["id"] for s in ("components", "contracts") for i in structured[s]]
        + ["choice"]
    ]
    engine = Engine([turn(review(coherence=coherence))])
    async with replay(engine).run(found, TEXTS) as done:
        tdd = await done.service.document(done.document_id)
        assert tdd.doc_type == "tdd" and tdd.parent_id is not None
        frd = await done.service.document(tdd.parent_id)
        assert frd.doc_type == "frd" and frd.parent_id is not None
        assert await done.service.latest_ratified(frd.id)
        assert await done.service.latest_ratified(frd.parent_id)
        assert (done.run.state, done.refused) == ("succeeded", False)


def test_each_control_case_can_be_copied():
    for found in control_cases():
        check_copy(load_declaration(), found.documents)


@pytest.mark.parametrize(
    ("at", "section", "left"),
    [(0, "goals", {"goals": []}), (1, "parent-prd-link", {})],
    ids=["a parent that cannot be ratified", "no link to the parent"],
)
async def test_check_copy_refuses_what_a_replay_cannot_copy(
    at: int, section: str, left: dict[str, Any]
):
    documents = list(case("import-frd").documents)
    content = dict(documents[at].content)
    kept = {k: v for k, v in dict(content["structured"]).items() if k != section}  # type: ignore[call-overload]
    documents[at] = replace(documents[at], content={**content, "structured": {**kept, **left}})
    broken = replace(case("import-frd"), documents=tuple(documents))
    with pytest.raises((ValueError, LookupError)):
        check_copy(load_declaration(), broken.documents)
    with pytest.raises(ReplayFailed, match="RatificationRefused|KeyError"):
        async with replay(Engine([])).run(broken, TEXTS):
            pass


async def test_two_replays_at_the_same_time_each_have_their_own_text_and_schema():
    async def one(text: str) -> tuple[str, str]:
        engine = Engine([turn(review(new_items=[FINDING]))])
        async with replay(engine).run(case(), {**TEXTS, "review-find.md": text}) as done:
            assert len(await done.store.threads(done.document_id)) == 1
            assert text in engine.options[0]["system_prompt"]
        return engine.stores[0].schema_name, engine.options[0]["system_prompt"]

    texts = ["Alpha.", "Beta.", "Gamma.", "Delta."]
    found = await asyncio.gather(*(one(t) for t in texts))
    assert len({schema for schema, _ in found}) == 4
    for text, (_, prompt) in zip(texts, found, strict=True):
        assert [t for t in texts if t in prompt] == [text]


async def test_the_schema_of_the_owner_is_unchanged(meridian_store: MeridianStore):
    await saved_prd(AuthoringService(meridian_store, load_declaration()))
    before = await rows_of(meridian_store.schema_name)
    assert before["document"] == 1
    async with replay(Engine([turn(review(new_items=[FINDING]))])).run(case(), TEXTS):
        pass
    assert await rows_of(meridian_store.schema_name) == before


async def test_the_schema_goes_away():
    engine = Engine([turn(review())])
    async with replay(engine).run(case(), TEXTS):
        assert not await gone(engine)
    assert await gone(engine)


async def test_the_schema_goes_away_when_the_block_raises():
    engine = Engine([turn(review())])
    with pytest.raises(LookupError, match="the block"):
        async with replay(engine).run(case(), TEXTS):
            raise LookupError("the block")
    assert await gone(engine)


async def enter(engine: Engine) -> None:
    async with replay(engine).run(case(), TEXTS):
        raise AssertionError("the turn never ends")


@pytest.mark.parametrize("again", [False, True], ids=["one-cancel", "a-cancel-at-each-step"])
async def test_a_cancel_in_the_turn_closes_the_session_and_drops_the_schema(again: bool):
    engine = Engine([], gate=asyncio.Event())
    task = asyncio.create_task(enter(engine))
    await asyncio.wait_for(engine.turning.wait(), 30)
    task.cancel()
    while again and not task.done():
        await asyncio.sleep(0.005)
        task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert engine.sessions[0][3].closed
    assert await gone(engine)


async def test_a_cancel_while_the_schema_is_made_leaves_no_schema(
    monkeypatch: pytest.MonkeyPatch,
):
    names: list[str] = []
    started = asyncio.Event()
    migrate = MeridianStore.apply_migrations

    async def apply(self: MeridianStore) -> None:
        names.append(self.schema_name)
        started.set()
        await migrate(self)

    monkeypatch.setattr(MeridianStore, "apply_migrations", apply)
    task = asyncio.create_task(enter(Engine([])))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert names[0] not in await schemas(dsn())


async def test_an_answer_that_fails_the_checks_two_times_is_refused():
    engine = Engine([turn(WRONG), turn(WRONG)])
    async with replay(engine, attempts(2)).run(case(), TEXTS) as done:
        assert done.refused is True
        assert (done.run.state, done.run.attempts) == ("failed", 2)


@pytest.mark.parametrize("last", [turn(WRONG), turn(review()), OSError("GOAL-ACME-999 is gone")])
async def test_the_log_of_a_replay_has_no_message_of_a_check(
    last: object, caplog: pytest.LogCaptureFixture
):
    """A message can quote the document, which can be one of the owner."""
    caplog.set_level(logging.INFO, "meridian")
    with marked_runs("replay", {}), suppress(ReplayFailed):
        async with replay(Engine([turn(WRONG), last]), attempts(2)).run(case(), TEXTS):
            pass
    assert "ended: state=" in caplog.text and "GOAL-ACME-999" not in caplog.text


async def test_an_error_of_a_replay_has_the_first_line_only():
    """The lines below it can have the refused row, with the text of the document."""
    engine = Engine([ValueError("a bad row\nDETAIL: Clerks lose orders")])
    with pytest.raises(ReplayFailed, match="^ValueError: a bad row$"):
        async with replay(engine, attempts(1)).run(case(), TEXTS):
            pass


async def test_an_answer_that_is_repaired_is_not_refused():
    engine = Engine([turn(WRONG), turn(review())])
    async with replay(engine, attempts(2)).run(case(), TEXTS) as done:
        assert (done.refused, done.run.state) == (False, "succeeded")


async def test_a_lost_connection_is_not_the_fault_of_the_prompt():
    engine = Engine([nothing("usage limit reached")] * 2)
    with pytest.raises(ReplayFailed, match="^usage limit reached$"):
        async with replay(engine, attempts(2)).run(case(), TEXTS):
            pass
    assert await gone(engine)


@pytest.mark.parametrize("last", [nothing("usage limit reached"), OSError("no connection")])
async def test_a_failure_in_the_repair_is_not_the_fault_of_the_prompt(last: object):
    """The attempt log has no entry for a turn that raised, so its last entry is an older one."""
    with pytest.raises(ReplayFailed):
        async with replay(Engine([turn(WRONG), last]), attempts(2)).run(case(), TEXTS):
            pass


async def test_the_time_limit_in_the_repair_is_not_the_fault_of_the_prompt():
    async def never(_: FakeSession) -> object:
        return await asyncio.Event().wait()

    settings = RunnerSettings(limits={"review": Limits(time_cap_seconds=1.0, max_attempts=2)})
    with pytest.raises(ReplayFailed, match="time cap"):
        async with replay(Engine([turn(WRONG), never]), settings).run(case(), TEXTS):
            pass


async def test_a_refused_database_connection_is_a_failed_replay_and_shows_no_dsn():
    closed = "postgresql://someone:secret-word@127.0.0.1:1/closed_test"
    unreachable = ReviewReplay(
        ScratchSchemas(closed), Engine([]).on, load_declaration(), RunnerSettings()
    )
    with pytest.raises(ReplayFailed, match="^OperationalError: ") as failed:
        async with unreachable.run(case(), TEXTS):
            pass
    printed = "".join(traceback.format_exception(failed.value))
    assert "secret-word" not in printed and "someone" not in printed


@pytest.mark.parametrize(
    ("owner", "step"), [(MeridianStore, "save_revision"), (AuthoringService, "start_run")]
)
async def test_an_error_before_the_review_is_a_failed_replay(
    monkeypatch: pytest.MonkeyPatch, owner: type, step: str
):
    async def fails(*_: object, **__: object) -> None:
        raise PoolTimeout("no connection to postgresql://someone:secret-word@host/db\nsecond line")

    monkeypatch.setattr(owner, step, fails)
    engine = Engine([])
    with pytest.raises(ReplayFailed) as failed:
        async with replay(engine).run(case(), TEXTS):
            pass
    assert str(failed.value) == "PoolTimeout: no connection to postgresql://host/db"
    assert "secret-word" not in "".join(traceback.format_exception(failed.value))


async def test_a_database_error_of_the_block_stays_as_it_is():
    with pytest.raises(PoolTimeout, match="^of the block$"):
        async with replay(Engine([turn(review())])).run(case(), TEXTS):
            raise PoolTimeout("of the block")


async def test_the_replay_has_no_sources_no_web_and_no_side_pass():
    every_switch = RunnerSettings(
        web_lookups=True, consistency_pass=True, rating_pass=True, explain_pass=True,
        completeness_pass=True, examples_pass=True, owner_brief_pass=True, appraisal=True,
    )  # fmt: skip
    engine = Engine(
        [turn(review(new_items=[FINDING]))],
        caps=EngineCapabilities(web_search="gated", fetch_url="gated"),
    )
    async with replay(engine, every_switch).run(case(), TEXTS) as done:
        (options,) = engine.options  # one session: no side pass
        assert (tuple(options["tools"]), options["web"]) == ((), None)
        assert len(await done.store.agent_sessions(done.run.id)) == 1


@pytest.fixture
async def own_database() -> AsyncIterator[str]:
    """A database of this test alone: `drop_left` would drop the live schemas of other tests."""
    name = f"improve_{uuid4().hex[:12]}_test"
    async with await psycopg.AsyncConnection.connect(dsn(), autocommit=True) as conn:
        await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield require_test_dsn(make_conninfo(dsn(), dbname=name))
        finally:
            await conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


async def test_drop_left_drops_only_its_own_schemas(own_database: str):
    left = {"improve_0123456789ab", "improve_ffffffffffff"}
    stay = {
        "improve_notes",
        "improve_0123456789abc",
        "improve_0123456789a",
        "my_improve_0123456789ab",
        "improve_0123456789AB",
        "improveX0123456789ab",
    }
    async with await psycopg.AsyncConnection.connect(own_database, autocommit=True) as conn:
        for name in left | stay:
            await conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        await conn.execute("CREATE TABLE improve_0123456789ab.document (id int)")
    scratch = ScratchSchemas(own_database)
    assert await scratch.drop_left() == 2
    assert (await schemas(own_database)) & (left | stay) == stay
    assert await scratch.drop_left() == 0
