"""The `verified` review and the evidence record (design-evidence §1.4): the code decides
whether a cited place is unchanged; only a changed place goes to the review; one row per
marker per review run, in the table `evidence_check` (migration 0016)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
import test_describe_runner
from psycopg.errors import UndefinedColumn, UndefinedTable
from test_describe_runner import cite, git, runner, tdd
from test_draft_runner import FakeEngine, FakeSession
from test_frd import change
from test_revise_runner import turn
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

sources = test_describe_runner.sources  # app.py and db.py in source `app`


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def entry(entity: str, evidence: str) -> dict[str, object]:
    item = {
        "entity": entity,
        "kind": "component",
        "description": "A service.",
        "as_of": "2026-11-17",
        "evidence": [evidence],
    }
    return change(DESCRIBE_SECTION, item)


async def described(
    service: AuthoringService, store: MeridianStore, sources: dict[str, Any]
) -> tuple[UUID, str, str]:
    """A TDD whose Current Architecture cites app.py line 1 and the whole of db.py."""
    doc_id = await tdd(service, store)
    on_app, on_db = cite(sources, "app.py") + "#L1", cite(sources, "db.py")

    async def step(session: FakeSession) -> EngineTurn:
        read = {t.name: t for t in session.tools}["read_file"].handler
        await read(source="app", path="app.py")
        await read(source="app", path="db.py")
        changes = [entry("#app", on_app), entry("#db", on_db)]
        return turn(
            {
                "suggestions": [{"reason": "The current architecture.", "changes": changes}],
                "review_items": [],
            }
        )

    runs = runner(service, FakeEngine([step]), sources)
    await runs.start_describe(doc_id, ["app"])
    await runs.wait_idle()
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    return doc_id, on_app, on_db


def push_db_change(sources: dict[str, Any]) -> str:
    root = sources["app"][0]
    (root / "db.py").write_text("connect(retry=3)\n")
    git(root, "commit", "-qam", "retry")
    git(root, "push", "-q", "origin", "main")
    return git(root, "rev-parse", "HEAD")


def review(**over: Any) -> dict[str, Any]:
    return {"new_items": [], "replies": [], "answered": [], "judgements": [], **over}


TO_READ = "# The evidence to read"


async def reviewed(
    service: AuthoringService, doc_id: UUID, sources: dict[str, Any], *turns: EngineTurn
) -> tuple[UUID, list[str]]:
    """One review run of `doc_id` with the scripted `turns`: its run id and its prompts."""
    await service.request_review(doc_id, operator())
    fake = FakeEngine(list(turns))
    runs = runner(service, fake, sources)
    chains = RunCoordinator(runs)
    run = await chains.start_review(doc_id)
    await chains.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    ((_, _, _, session),) = fake.sessions
    return run.id, session.prompts


def listed(prompt: str) -> str:
    return prompt.split(TO_READ)[1] if TO_READ in prompt else ""


def answers(**results: str) -> EngineTurn:
    checks = [{"evidence": cite, "result": result} for cite, result in results.items()]
    return turn(review(evidence_checks=checks))


async def results(service: AuthoringService, doc_id: UUID) -> dict[str, str]:
    return {r.evidence: r.result for r in await service.evidence.latest_evidence_checks(doc_id)}


async def test_each_cite_is_verified_once_and_read_again_when_its_place_changes(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, on_db = await described(service, meridian_store, sources)

    # the first review reads each new cite, unchanged ones included
    run_id, prompts = await reviewed(
        service, doc_id, sources, answers(**{on_app: "verified", on_db: "verified"})
    )
    assert on_app in listed(prompts[0]) and on_db in listed(prompts[0])
    assert await results(service, doc_id) == {on_app: "verified", on_db: "verified"}
    rows = await service.evidence.latest_evidence_checks(doc_id)
    assert {(r.run_id, r.commit_checked, r.kind) for r in rows} == {
        (run_id, sources["app"][1], "git")
    }
    [app] = [r for r in rows if r.evidence == on_app]
    assert (app.path, app.lines, app.commit_cited) == ("app.py", (1, 1), sources["app"][1])

    # verified before and unchanged: skipped, nothing to read
    _, prompts = await reviewed(service, doc_id, sources, turn(review()))
    assert TO_READ not in prompts[0]
    assert await results(service, doc_id) == {on_app: "current", on_db: "current"}

    # a verified cite whose place changed is read again
    new = push_db_change(sources)
    _, prompts = await reviewed(service, doc_id, sources, answers(**{on_db: "verified"}))
    assert on_db in listed(prompts[0]) and on_app not in listed(prompts[0])
    assert new in listed(prompts[0]) and "the cited place changed" in listed(prompts[0])
    assert await results(service, doc_id) == {on_app: "current", on_db: "changed-true"}

    # found true after the change, and nothing changed since: skipped
    _, prompts = await reviewed(service, doc_id, sources, turn(review()))
    assert TO_READ not in prompts[0]
    assert await results(service, doc_id) == {on_app: "current", on_db: "current"}


async def test_a_listed_cite_needs_an_answer_and_a_finding_is_read_again(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, on_db = await described(service, meridian_store, sources)
    finding = {
        "kind": "finding",
        "rating": "blocking",
        "class": "conflict",
        "section": DESCRIBE_SECTION,
        "item": None,
        "note": f"The statement does not match {on_db}: it does not retry.",
    }
    _, prompts = await reviewed(
        service,
        doc_id,
        sources,
        answers(**{on_app: "verified"}),  # no answer for db.py
        answers(**{on_app: "verified", on_db: "finding"}),  # no item cites db.py
        turn(
            review(
                new_items=[finding],
                evidence_checks=[
                    {"evidence": on_app, "result": "verified"},
                    {"evidence": on_db, "result": "finding"},
                ],
            )
        ),
    )
    assert "evidence-answer" in prompts[1] and on_db in prompts[1]
    assert "evidence-answer" in prompts[2]
    [thread] = await service.threads(doc_id)
    rows = {r.evidence: r for r in await service.evidence.latest_evidence_checks(doc_id)}
    assert (rows[on_db].result, rows[on_db].thread_id) == ("finding", thread.id)
    assert rows[on_app].result == "verified"

    # the finding is open: the next review does not read the cite and raises no second item
    _, prompts = await reviewed(service, doc_id, sources, turn(review()))
    assert TO_READ not in prompts[0]
    rows = {r.evidence: r for r in await service.evidence.latest_evidence_checks(doc_id)}
    assert (rows[on_db].result, rows[on_db].thread_id) == ("finding", thread.id)
    assert [t.id for t in await service.threads(doc_id)] == [thread.id]

    # the owner closed the finding: the cite was never verified, so it is read again
    await service.reject_item(thread.id, "It retries.", operator())
    _, prompts = await reviewed(service, doc_id, sources, answers(**{on_db: "verified"}))
    assert on_db in listed(prompts[0]) and on_app not in listed(prompts[0])
    assert await results(service, doc_id) == {on_app: "current", on_db: "verified"}


async def test_a_rewritten_statement_that_keeps_its_cite_is_read_again(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, on_db = await described(service, meridian_store, sources)
    await reviewed(service, doc_id, sources, answers(**{on_app: "verified", on_db: "verified"}))
    revision = await meridian_store.latest_revision(doc_id)
    assert revision is not None
    [app] = [
        i
        for i in StoredContent.model_validate(revision.content).structured[DESCRIBE_SECTION]
        if on_app in i["evidence"]
    ]
    fields = {k: v for k, v in app.items() if k not in ("id", "block_id")}
    edit = BlockEdit(block_id=str(app["block_id"]), fields={**fields, "description": "Two."})
    await service.save(
        doc_id, base_seq=revision.seq, proposal_id=None, edits=[edit], actor=operator()
    )

    _, prompts = await reviewed(service, doc_id, sources, answers(**{on_app: "verified"}))

    assert on_app in listed(prompts[0]) and on_db not in listed(prompts[0])
    assert await results(service, doc_id) == {on_app: "verified", on_db: "current"}


async def test_a_cite_the_code_cannot_check_is_a_finding_and_a_prd_has_no_rows(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, _ = await described(service, meridian_store, sources)
    await service.request_review(doc_id, operator())
    lib = {"lib": sources["lib"]}  # no `app`
    runs = runner(service, FakeEngine([turn(review()), turn(review())]), lib)
    chains = RunCoordinator(runs)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    rows = await service.evidence.latest_evidence_checks(doc_id)
    assert {r.result for r in rows} == {"finding"} and len(rows) == 2
    threads = {t.id for t in await service.threads(doc_id)}
    assert {t.severity for t in await service.threads(doc_id)} == {"blocking"}
    assert {r.thread_id for r in rows} == threads and len(threads) == 2
    notes = [m.body for m in await service.thread_messages(doc_id)]
    assert any(on_app in n and "did not read" in n for n in notes)

    # the code's findings are open: a second review links them and raises no new item
    await service.request_review(doc_id, operator())
    run = await chains.start_review(doc_id)
    await chains.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert {t.id for t in await service.threads(doc_id)} == threads
    assert {r.thread_id for r in await service.evidence.latest_evidence_checks(doc_id)} == threads


async def test_one_changed_marker_sends_all_markers_of_its_block(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    """design-review-loop §6: when one cite of a statement must be read, every cite of that
    block is read again."""
    doc_id = await tdd(service, meridian_store)
    on_app, on_db = cite(sources, "app.py") + "#L1", cite(sources, "db.py")

    async def step(session: FakeSession) -> EngineTurn:
        read = {t.name: t for t in session.tools}["read_file"].handler
        await read(source="app", path="app.py")
        await read(source="app", path="db.py")
        changes = [test_describe_runner.entry([on_app, on_db])]
        return turn(
            {
                "suggestions": [{"reason": "The current architecture.", "changes": changes}],
                "review_items": [],
            }
        )

    runs = runner(service, FakeEngine([step]), sources)
    await runs.start_describe(doc_id, ["app"])
    await runs.wait_idle()
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    await reviewed(service, doc_id, sources, answers(**{on_app: "verified", on_db: "verified"}))

    push_db_change(sources)  # db.py's place changed; app.py's did not
    _, prompts = await reviewed(
        service, doc_id, sources, answers(**{on_app: "verified", on_db: "verified"})
    )

    assert on_db in listed(prompts[0]) and on_app in listed(prompts[0])
    assert await results(service, doc_id) == {on_app: "verified", on_db: "changed-true"}


@pytest.mark.fresh_schema
async def test_migration_0016_creates_and_drops_the_table(meridian_store: MeridianStore):
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        ids = ("0016-evidence-check", "0017-evidence-block-hash")
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id in ids)
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def exists() -> bool:
        try:
            await meridian_store.latest_evidence_checks(uuid4())
        except UndefinedTable:
            return False
        return True

    assert await exists()
    await asyncio.to_thread(run, "rollback")
    assert not await exists()
    await asyncio.to_thread(run, "apply")
    assert await exists()


@pytest.mark.fresh_schema
async def test_migration_0017_adds_the_block_hash_and_rolls_back(meridian_store: MeridianStore):
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(
            lambda m: m.id == "0017-evidence-block-hash"
        )
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def has_column() -> bool:
        try:
            await meridian_store.latest_evidence_checks(uuid4())
        except UndefinedColumn:
            return False
        return True

    assert await has_column()
    await asyncio.to_thread(run, "rollback")
    assert not await has_column()
    await asyncio.to_thread(run, "apply")
    assert await has_column()


@pytest.mark.fresh_schema
async def test_migration_0021_adds_the_revision_note_and_rolls_back(meridian_store: MeridianStore):
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0021-engine-revision")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def has_column() -> bool:
        try:
            await meridian_store.latest_revision(uuid4())
        except UndefinedColumn:
            return False
        return True

    assert await has_column()
    await asyncio.to_thread(run, "rollback")
    assert not await has_column()
    await asyncio.to_thread(run, "apply")
    assert await has_column()
