"""The `verified` review and the evidence record (design-evidence §1.4): the code decides
whether a cited place is unchanged; only a changed place goes to the review; one row per
marker per review run, in the table `evidence_check` (migration 0016)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
import test_describe_runner
from psycopg.errors import UndefinedTable
from test_describe_runner import cite, git, runner, tdd
from test_draft_runner import FakeEngine, FakeSession
from test_frd import change
from test_revise_runner import turn
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DESCRIBE_SECTION
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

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


async def test_a_review_checks_each_marker_and_writes_one_row_each(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, on_db = await described(service, meridian_store, sources)
    new = push_db_change(sources)
    await service.request_review(doc_id, operator())
    answer = review(evidence_checks=[{"evidence": on_db, "result": "changed-true"}])
    fake = FakeEngine([turn(answer)])
    runs = runner(service, fake, sources)

    run = await runs.start_review(doc_id)
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    ((_, system, schema, session),) = fake.sessions
    assert "verified:" in system and "does it cite its evidence?" in system
    assert "evidence_checks" in schema["properties"]  # type: ignore[operator]
    changed = session.prompts[0].split("# The evidence that changed")[1]
    assert on_db in changed and on_app not in changed and new in changed
    rows = await service.latest_evidence_checks(doc_id)
    assert [(r.evidence, r.result, r.thread_id) for r in rows] == sorted(
        [(on_app, "current", None), (on_db, "changed-true", None)]
    )
    assert {(r.run_id, r.commit_checked, r.kind) for r in rows} == {(run.id, new, "git")}
    [app] = [r for r in rows if r.evidence == on_app]
    assert (app.path, app.lines, app.commit_cited) == ("app.py", (1, 1), sources["app"][1])


async def test_a_changed_marker_needs_an_answer_and_a_finding_cites_it(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, on_db = await described(service, meridian_store, sources)
    push_db_change(sources)
    await service.request_review(doc_id, operator())
    finding = {
        "kind": "finding",
        "rating": "blocking",
        "class": "conflict",
        "section": DESCRIBE_SECTION,
        "item": None,
        "note": f"The evidence changed since the cite: {on_db} now retries.",
    }
    fake = FakeEngine(
        [
            turn(review()),  # no answer for db.py
            turn(review(evidence_checks=[{"evidence": on_db, "result": "finding"}])),  # no item
            turn(
                review(
                    new_items=[finding],
                    evidence_checks=[{"evidence": on_db, "result": "finding"}],
                )
            ),
        ]
    )
    runs = runner(service, fake, sources)

    run = await runs.start_review(doc_id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 3)
    ((_, _, _, session),) = fake.sessions
    assert "evidence-answer" in session.prompts[1] and on_db in session.prompts[1]
    assert "evidence-answer" in session.prompts[2]
    [thread] = await service.threads(doc_id)
    rows = {r.evidence: r for r in await service.latest_evidence_checks(doc_id)}
    assert (rows[on_db].result, rows[on_db].thread_id) == ("finding", thread.id)
    assert rows[on_app].result == "current"


async def test_a_cite_the_code_cannot_check_is_a_finding_and_a_prd_has_no_rows(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, _ = await described(service, meridian_store, sources)
    await service.request_review(doc_id, operator())
    runs = runner(service, FakeEngine([turn(review())]), {"lib": sources["lib"]})  # no `app`

    run = await runs.start_review(doc_id)
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    rows = await service.latest_evidence_checks(doc_id)
    assert {r.result for r in rows} == {"finding"} and len(rows) == 2
    threads = {t.id for t in await service.threads(doc_id)}
    assert {t.severity for t in await service.threads(doc_id)} == {"blocking"}
    assert {r.thread_id for r in rows} == threads and len(threads) == 2
    notes = [m.body for m in await service.thread_messages(doc_id)]
    assert any(on_app in n and "did not read" in n for n in notes)


@pytest.mark.fresh_schema
async def test_migration_0016_creates_and_drops_the_table(meridian_store: MeridianStore):
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0016-evidence-check")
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
