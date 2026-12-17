"""The end of one merged or closed PR, with the real store and a real run folder; the ticket
service is a recording fake."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from test_development_publish import link_row
from test_development_store import make_tdd, new_run

from meridian.adapters.store import MeridianStore
from meridian.application.development.ports import DevEventRow, DevRunRow, NewEvent, PullState
from meridian.application.development.prend import PrEnd
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import TicketLinkRow
from meridian.application.tickets.ports import TrackerError

URL = "https://github.com/o/app/pull/7"
HEAD = "a" * 40
AT = datetime(2026, 12, 15, 9, 30, tzinfo=UTC)
MERGED = PullState("closed", True, "github:octo", AT, HEAD, None, "unknown")
CLOSED = replace(MERGED, merged=False, merged_by=None, merged_at=None)


@dataclass
class Tickets:
    calls: list[tuple[Any, ...]] = field(default_factory=list)
    fail: Exception | None = None

    async def pr_merged(self, row: TicketLinkRow, url: str) -> None:
        self.calls.append(("pr_merged", row.number, url))
        if self.fail:
            raise self.fail

    async def pr_closed(self, row: TicketLinkRow, url: str, reason: str | None) -> None:
        self.calls.append(("pr_closed", row.number, url, reason))


@dataclass
class World:
    store: MeridianStore
    ws: Workspaces
    run_id: UUID
    tickets: Tickets = field(default_factory=Tickets)
    ticket: TicketLinkRow | None = field(default_factory=link_row)

    @property
    def folder(self) -> Path:
        return self.ws.folder(self.run_id).root

    async def run(self) -> DevRunRow:
        run = await self.store.dev_run(self.run_id)
        assert run is not None
        return run

    async def end(self, pull: PullState) -> DevRunRow:
        """A new `PrEnd` on the run as stored, as each poll builds it."""
        end = PrEnd(
            self.store, self.ws, self.tickets, await self.run(), self.ticket,  # type: ignore[arg-type]
        )  # fmt: skip
        await end.end(pull)
        return await self.run()

    async def events(self, kind: str) -> list[DevEventRow]:
        return [e for e in await self.store.dev_events(self.run_id) if e.kind == kind]


@pytest.fixture
async def world(meridian_store: MeridianStore, tmp_path: Path) -> World:
    """A `pr_open` run with a folder that holds a file."""
    tdd = await make_tdd(meridian_store)
    [run] = await meridian_store.start_development(tdd, 1, [new_run("WO-1")])
    assert await meridian_store.change_run(
        run.id, "waiting", "pr_open", None, head_sha=HEAD, pr_number=7, pr_url=URL
    )
    world = World(meridian_store, Workspaces(tmp_path / "work"), run.id)
    (world.folder / "repo").mkdir(parents=True)
    (world.folder / "repo" / "a.txt").write_text("a\n")
    return world


async def test_a_merge_closes_the_ticket_removes_the_folder_and_ends_the_run(world: World) -> None:
    before = datetime.now(UTC)
    run = await world.end(MERGED)
    assert world.tickets.calls == [("pr_merged", "#1", URL)]
    assert not world.folder.exists()
    assert (run.state, run.merged_by, run.merged_at) == ("merged", "github:octo", AT)
    assert run.ended_at is not None and run.ended_at >= before
    [event] = await world.events("merged")
    assert (event.actor, event.sha, event.detail) == ("meridian", HEAD, {})


async def test_a_close_comments_with_the_reason_of_the_last_close_event(world: World) -> None:
    for reason in ("Not now.", "PR #9 does this."):
        event = NewEvent("human:owner", "close", HEAD, {"reason": reason})
        await world.store.add_event(world.run_id, event)
    run = await world.end(CLOSED)
    assert world.tickets.calls == [("pr_closed", "#1", URL, "PR #9 does this.")]
    assert not world.folder.exists()
    assert (run.state, run.merged_by, run.merged_at) == ("closed", None, None)
    assert run.ended_at is not None
    [closed] = await world.events("closed")
    assert (closed.actor, closed.sha, closed.detail) == ("meridian", HEAD, {})


async def test_a_close_on_github_has_no_reason(world: World) -> None:
    run = await world.end(CLOSED)
    assert world.tickets.calls == [("pr_closed", "#1", URL, None)]
    assert run.state == "closed" and not world.folder.exists()


async def test_a_ticket_error_is_kept_in_the_event(world: World) -> None:
    world.tickets.fail = TrackerError("Plane said 500: x")
    run = await world.end(MERGED)
    assert run.state == "merged" and not world.folder.exists()
    [event] = await world.events("merged")
    assert event.detail == {"ticket_error": "TrackerError: Plane said 500: x"}


async def test_a_run_with_no_ticket_ends(world: World) -> None:
    world.ticket = None
    run = await world.end(MERGED)
    assert run.state == "merged" and not world.folder.exists()
    assert world.tickets.calls == []
    assert [e.detail for e in await world.events("merged")] == [{}]


async def test_a_stop_before_the_state_change_is_run_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def stopped(*args: object, **fields: object) -> bool:
        raise RuntimeError("Meridian stopped")

    with monkeypatch.context() as patch:
        patch.setattr(world.store, "change_run", stopped)
        with pytest.raises(RuntimeError, match="Meridian stopped"):
            await world.end(MERGED)
    assert (await world.run()).state == "pr_open"
    assert not world.folder.exists()  # the state is last
    run = await world.end(MERGED)
    assert run.state == "merged" and len(await world.events("merged")) == 1


async def test_a_stopped_run_ends_too(world: World) -> None:
    assert await world.store.change_run(world.run_id, "pr_open", "stopped", None)
    run = await world.end(MERGED)
    assert run.state == "merged" and not world.folder.exists()
