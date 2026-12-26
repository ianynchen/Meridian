"""The versions of the review prompt, as the database records them (MERIDIAN-260)."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from opentelemetry import trace
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from span_recorder import SpanRecorder
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.prompt_versions import PromptVersionTable
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.assistants import prompts
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    part_texts,
    review_file_version,
    review_files,
    review_prompt_version,
    texts_in_use,
    use_version,
)
from meridian.application.identity import operator
from meridian.application.improvement import telemetry
from meridian.application.improvement.ports import Improvement, PromptChange
from meridian.application.improvement.report import first_report, report_to_json
from meridian.application.improvement.versions import NotPossible, PromptVersions

BY = operator()
FILE = review_file_version()
NEXT = FILE + 1
START = datetime(2026, 12, 26, tzinfo=UTC)


def new_texts(find: str = "New.") -> dict[str, str]:
    return part_texts(REVIEW_PARTS) | {"review-find.md": find}


@pytest.fixture
def table(meridian_store: MeridianStore) -> ImprovementTable:
    return ImprovementTable(meridian_store)


@pytest.fixture
def versions(meridian_store: MeridianStore) -> PromptVersions:
    return PromptVersions(PromptVersionTable(meridian_store))


async def ended(table: ImprovementTable, minute: int = 0, **over: Any) -> UUID:
    """An improvement that ended with a better text, `minute` minutes after the first one."""
    texts, at = part_texts(REVIEW_PARTS), START + timedelta(minutes=minute)
    row = Improvement(
        id=uuid4(), prompt="review", state="ended", rounds=1, started_by=BY.as_str(),
        started_at=at, ended_at=at, start_texts=texts, base_texts=review_files(),
        best_texts=new_texts(), report=first_report(texts, 1), outcome="clearly-better",
        error=None,
    )  # fmt: skip
    row = replace(row, **over)
    await table.add(row)
    return row.id


async def row_of(table: ImprovementTable, improvement_id: UUID) -> Improvement:
    return next(row for row in await table.all() if row.id == improvement_id)


async def numbers(versions: PromptVersions) -> list[tuple[int, UUID | None, bool, bool]]:
    return [
        (v.version, v.improvement_id, v.in_use, v.usable) for v in (await versions.shown()).versions
    ]


def change_file(monkeypatch: pytest.MonkeyPatch, changed: str) -> None:
    """An update of Meridian that changes the file `changed`; the process starts again."""
    load = prompts._load

    def updated(name: str) -> prompts.PromptFile:
        file = load(name)
        return file._replace(body="Updated.", digest="updated") if name == changed else file

    monkeypatch.setattr(prompts, "_load", updated)
    use_version(None)


async def test_with_no_improvement_the_file_is_in_use(versions: PromptVersions) -> None:
    await versions.load()
    assert await numbers(versions) == [(FILE, None, True, True)]
    assert await versions.offer() is None
    assert await versions.left_text() is None
    assert review_prompt_version() == FILE


async def test_an_approved_text_is_the_next_version_and_in_use(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    found = await ended(table)
    offer = await versions.offer()
    assert offer is not None and offer.id == found
    assert await versions.approve(found, BY) == NEXT
    assert review_prompt_version() == NEXT
    assert texts_in_use(REVIEW_PARTS) == new_texts()
    assert await numbers(versions) == [(NEXT, found, True, True), (FILE, None, False, True)]
    row = await row_of(table, found)
    assert (row.decision, row.decided_by, row.version) == ("approved", BY.as_str(), NEXT)
    assert row.decided_at is not None
    assert await versions.offer() is None


async def test_a_second_approval_is_refused(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    found = await ended(table)
    await versions.approve(found, BY)
    with pytest.raises(NotPossible, match="has a decision already"):
        await versions.approve(found, BY)
    with pytest.raises(NotPossible, match="has a decision already"):
        await versions.refuse(found, "Too long.", BY)
    assert [n for n, *_ in await numbers(versions)] == [NEXT, FILE]


async def test_of_two_decisions_at_the_same_time_one_counts(
    table: ImprovementTable, versions: PromptVersions, meridian_store: MeridianStore
) -> None:
    other = PromptVersions(PromptVersionTable(meridian_store))  # shares only the database
    found = await ended(table)
    both = await asyncio.gather(
        versions.approve(found, BY), other.approve(found, BY), return_exceptions=True
    )
    assert {type(result) for result in both} == {int, NotPossible}
    assert [n for n, *_ in await numbers(versions)] == [NEXT, FILE]


async def test_an_approval_whose_caller_is_cancelled_is_whole(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    found = await ended(table)
    approval = asyncio.create_task(versions.approve(found, BY))
    await asyncio.sleep(0)
    approval.cancel()
    with pytest.raises(asyncio.CancelledError):
        await approval
    assert (await row_of(table, found)).version == NEXT
    assert review_prompt_version() == NEXT


async def test_the_process_uses_the_last_choice_of_the_database(
    table: ImprovementTable, meridian_store: MeridianStore
) -> None:
    """The first choice is late between its commit and its use."""
    committed, go_on = asyncio.Event(), asyncio.Event()

    class Slow(PromptVersionTable):
        @asynccontextmanager
        async def change(self) -> AsyncIterator[PromptChange]:
            async with super().change() as change:
                yield change
            if not committed.is_set():
                committed.set()
                await go_on.wait()

    found = await ended(table)
    await PromptVersions(PromptVersionTable(meridian_store)).approve(found, BY)
    versions = PromptVersions(Slow(meridian_store))
    first = asyncio.create_task(versions.use(None, BY))
    await committed.wait()
    second = asyncio.create_task(versions.use(found, BY))
    await asyncio.sleep(0.2)
    go_on.set()
    await asyncio.gather(first, second)
    assert (await numbers(versions))[0] == (NEXT, found, True, True)
    assert review_prompt_version() == NEXT


async def test_a_refusal_needs_a_reason_and_goes_to_the_next_improvement(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    found = await ended(table)
    with pytest.raises(NotPossible, match="needs a reason"):
        await versions.refuse(found, " \n", BY)
    await versions.refuse(found, " Too long. ", BY)
    row = await row_of(table, found)
    assert (row.decision, row.decision_reason, row.version) == ("refused", "Too long.", None)
    assert row.decided_by == BY.as_str()
    assert await versions.offer() is None
    assert await versions.refusals() == ["Too long."]
    assert review_prompt_version() == FILE
    with pytest.raises(NotPossible, match="has a decision already"):
        await versions.approve(found, BY)


async def test_the_refusals_are_the_newest_five(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    for n in range(6):
        await versions.refuse(await ended(table, n), f"Reason {n}", BY)
    assert await versions.refusals() == [f"Reason {n}" for n in (5, 4, 3, 2, 1)]


async def test_the_owner_goes_back_to_the_file_and_to_the_version_again(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    found = await ended(table)
    await versions.approve(found, BY)
    await versions.use(None, BY)
    assert await numbers(versions) == [(NEXT, found, False, True), (FILE, None, True, True)]
    assert (review_prompt_version(), await versions.left_text()) == (FILE, None)
    assert texts_in_use(REVIEW_PARTS) == part_texts(REVIEW_PARTS)
    await versions.use(found, BY)
    assert await numbers(versions) == [(NEXT, found, True, True), (FILE, None, False, True)]
    assert texts_in_use(REVIEW_PARTS) == new_texts()


async def test_a_version_after_the_file_is_in_use_again_gets_a_new_number(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    await versions.approve(await ended(table), BY)
    await versions.use(None, BY)
    assert await versions.approve(await ended(table, 1), BY) == NEXT + 1


async def test_the_version_in_use_makes_no_new_choice(
    table: ImprovementTable, versions: PromptVersions, meridian_store: MeridianStore
) -> None:
    await versions.use(None, BY)
    found = await ended(table)
    await versions.approve(found, BY)
    await versions.use(found, BY)
    async with meridian_store.reading() as conn:
        cur = await conn.execute(
            meridian_store.query("SELECT improvement_id, chosen_by FROM {s}.prompt_choices")
        )
        assert await cur.fetchall() == [{"improvement_id": found, "chosen_by": BY.as_str()}]


async def test_no_other_version_while_an_improvement_runs_or_an_offer_waits(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    await versions.approve(await ended(table), BY)
    running = await ended(
        table, 1, state="running", ended_at=None, outcome=None, best_texts=None,
        start_texts=new_texts(),
    )  # fmt: skip
    with pytest.raises(NotPossible, match="An improvement runs"):
        await versions.use(None, BY)
    await table.end(running, "stopped", START)
    waits = await ended(table, 2, start_texts=new_texts(), best_texts=new_texts("Newer."))
    with pytest.raises(NotPossible, match="waits for your decision"):
        await versions.use(None, BY)
    assert review_prompt_version() == NEXT
    await versions.refuse(waits, "Too long.", BY)
    await versions.use(None, BY)
    assert review_prompt_version() == FILE


async def test_an_unknown_improvement_and_one_that_is_not_approved(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    for call in (
        versions.approve(uuid4(), BY),
        versions.refuse(uuid4(), "Too long.", BY),
        versions.use(uuid4(), BY),
    ):
        with pytest.raises(LookupError):
            await call
    with pytest.raises(NotPossible, match="not approved"):
        await versions.use(await ended(table), BY)


async def test_a_restart_uses_the_approved_text(
    table: ImprovementTable, versions: PromptVersions, meridian_store: MeridianStore
) -> None:
    await versions.approve(await ended(table), BY)
    use_version(None)
    await PromptVersions(PromptVersionTable(meridian_store)).load()
    assert review_prompt_version() == NEXT
    assert texts_in_use(REVIEW_PARTS) == new_texts()


# `review-system.md` is in no text of a version
@pytest.mark.parametrize("changed", ["review-system.md", "review-write.md"])
async def test_a_changed_file_is_in_use_again(
    table: ImprovementTable,
    versions: PromptVersions,
    monkeypatch: pytest.MonkeyPatch,
    changed: str,
) -> None:
    found = await ended(table)
    await versions.approve(found, BY)
    texts = new_texts()
    change_file(monkeypatch, changed)
    await versions.load()
    assert review_prompt_version() == FILE
    assert await numbers(versions) == [(NEXT, found, False, False), (FILE, None, True, True)]
    assert await versions.left_text() == texts
    with pytest.raises(NotPossible, match="files .* have changed"):
        await versions.use(found, BY)


async def test_the_owner_drops_the_left_text(
    table: ImprovementTable, versions: PromptVersions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also while an improvement runs: the file is in use already."""
    await versions.approve(await ended(table), BY)
    change_file(monkeypatch, "review-write.md")
    await versions.load()
    await ended(table, 1, state="running", ended_at=None, outcome=None, best_texts=None)
    await versions.use(None, BY)
    assert await versions.left_text() is None
    assert review_prompt_version() == FILE


async def test_a_file_that_changes_after_the_owner_went_back_to_it_leaves_no_text(
    table: ImprovementTable, versions: PromptVersions, monkeypatch: pytest.MonkeyPatch
) -> None:
    await versions.approve(await ended(table), BY)
    await versions.use(None, BY)
    change_file(monkeypatch, "review-write.md")
    await versions.load()
    assert await versions.left_text() is None


async def test_the_next_approval_after_a_changed_file(
    table: ImprovementTable, versions: PromptVersions, monkeypatch: pytest.MonkeyPatch
) -> None:
    await versions.approve(await ended(table), BY)
    change_file(monkeypatch, "review-write.md")
    await versions.load()
    texts = new_texts("Newer.")
    assert await versions.approve(await ended(table, 1, best_texts=texts), BY) == NEXT + 1
    assert review_prompt_version() == NEXT + 1
    assert texts_in_use(REVIEW_PARTS) == texts
    assert await versions.left_text() is None


async def test_a_second_press_repairs_a_process_that_missed_the_choice(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    found = await ended(table)
    await versions.approve(found, BY)
    use_version(None)  # the answer to the commit was lost
    await versions.use(found, BY)
    assert review_prompt_version() == NEXT


async def test_an_offer_ends_when_a_file_changes(
    table: ImprovementTable, versions: PromptVersions, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = await ended(table)
    change_file(monkeypatch, "review-system.md")
    assert await versions.offer() is None
    with pytest.raises(NotPossible, match="files .* have changed"):
        await versions.approve(found, BY)


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"start_texts": new_texts("Other.")}, "not in use now"),
        ({"outcome": "no-gain-shown"}, "no better text"),
        ({"state": "stopped", "outcome": None}, "no better text"),
    ],
)
async def test_what_is_no_offer(
    table: ImprovementTable, versions: PromptVersions, over: Mapping[str, Any], reason: str
) -> None:
    found = await ended(table, **over)
    assert await versions.offer() is None
    with pytest.raises(NotPossible, match=reason):
        await versions.approve(found, BY)


async def test_only_the_newest_text_is_the_offer(
    table: ImprovementTable, versions: PromptVersions
) -> None:
    old, new = await ended(table), await ended(table, 1, outcome="smaller-gain")
    offer = await versions.offer()
    assert offer is not None and offer.id == new
    with pytest.raises(NotPossible, match="newer text"):
        await versions.approve(old, BY)


async def test_the_reports_are_not_read(
    table: ImprovementTable, versions: PromptVersions, meridian_store: MeridianStore
) -> None:
    """Each page asks for the offer every few seconds, and a report has each text that was tried."""
    found = await ended(table)
    async with meridian_store.transaction() as conn:
        await conn.execute(meridian_store.query("UPDATE {s}.improvements SET report = '[]'"))
    offer = await versions.offer()
    assert offer is not None and offer.id == found


async def test_only_an_approved_improvement_has_a_version(table: ImprovementTable) -> None:
    for over in ({"version": NEXT}, {"decision": "refused", "version": NEXT}):
        with pytest.raises(CheckViolation):
            await ended(table, **over)
    with pytest.raises(CheckViolation):
        await ended(table, decision="approved")


@pytest.mark.fresh_schema
async def test_an_improvement_from_before_the_migration_is_an_offer(
    table: ImprovementTable, versions: PromptVersions, meridian_store: MeridianStore
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0057-prompt-versions")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    await asyncio.to_thread(run, "rollback")
    found, texts = uuid4(), part_texts(REVIEW_PARTS)
    async with meridian_store.transaction() as conn:
        await conn.execute(
            meridian_store.query(
                "INSERT INTO {s}.improvements (id, prompt, state, rounds, started_by, started_at,"
                " ended_at, start_texts, best_texts, report, outcome)"
                " VALUES (%s, 'review', 'ended', 1, 'human:tester', %s, %s, %s, %s, %s,"
                " 'clearly-better')"
            ),
            (
                found, START, START, Jsonb(texts), Jsonb(new_texts()),
                Jsonb(report_to_json(first_report(texts, 1))),
            ),
        )  # fmt: skip
    await asyncio.to_thread(run, "apply")
    assert (await row_of(table, found)).base_texts == texts
    assert await versions.approve(found, BY) == NEXT


async def test_each_decision_is_a_log_line_and_an_event_of_its_request(
    table: ImprovementTable, meridian_store: MeridianStore, spans: SpanRecorder,
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    versions = PromptVersions(PromptVersionTable(meridian_store), telemetry.decided)
    caplog.set_level(logging.INFO, "meridian")
    refused, approved = await ended(table), await ended(table, 1, best_texts=new_texts("MARKER"))

    async def refuse_approved() -> None:
        with pytest.raises(NotPossible):
            await versions.refuse(approved, "MARKER", BY)

    acts: list[tuple[str, Callable[[], Awaitable[object]]]] = [
        ("approve", lambda: versions.approve(approved, BY)),
        ("not possible", refuse_approved),
        ("file", lambda: versions.use(None, BY)),
        ("file again", lambda: versions.use(None, BY)),
        ("refuse", lambda: versions.refuse(refused, "MARKER", BY)),
        ("version", lambda: versions.use(approved, BY)),
    ]
    for name, act in acts:
        with trace.get_tracer("api").start_as_current_span(name):
            await act()

    def event(decision: str, version: int) -> list[tuple[str, dict[str, object]]]:
        attributes = {
            "meridian.improvement.decision": decision, "meridian.prompt.version": version,
        }  # fmt: skip
        return [("meridian.prompt.decision", attributes)]

    assert {
        s.name: [(e.name, dict(e.attributes or {})) for e in s.events] for s in spans.ended
    } == {
        "approve": event("approved", NEXT),
        "not possible": [],
        "file": event("chosen", FILE),
        "file again": [],
        "refuse": event("refused", FILE),
        "version": event("chosen", NEXT),
    }
    lines = [r.getMessage() for r in caplog.records if r.name == telemetry.__name__]
    assert len(lines) == 4
    for line, version in zip(lines, (NEXT, FILE, FILE, NEXT), strict=True):
        assert f"version {version} " in line
    assert "MARKER" not in caplog.text and "MARKER" not in spans.text()
