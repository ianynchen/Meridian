"""The improvements of the review prompt over HTTP (MERIDIAN-259)."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from test_review_quality_api import judged

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.prompt_versions import PromptVersionTable
from meridian.application.assistants.prompts import REVIEW_PARTS, active_prompts, part_texts
from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.improvements import (
    Improvements,
    ImprovementSettings,
    Order,
)
from meridian.application.improvement.report import (
    CheckedCase,
    ImprovementReport,
    ReviewCounts,
    TriedText,
)
from meridian.application.improvement.versions import PromptVersions

URL = "/prompts/review"
STARTS = f"{URL}/improvements"
TEXTS = part_texts(REVIEW_PARTS)
BETTER = {**TEXTS, "review-find.md": "Look for less."}
SMALLER = Verdict("smaller-gain", ("It had 20% fewer.",), 0.2, 0.01)
OLD = ReviewCounts(10, 6.0, 3.0, 3.0, 1.0, 2.5, 0, 0.5)
NEW = ReviewCounts(10, 5.0, 3.0, 2.0, 1.0, 2.5, 1, 0.6)
DONE = ImprovementReport(
    "check", 7, 7, 60, 1.5,
    (TriedText(TEXTS, "", {"one": 0.5}, 0.5), TriedText(BETTER, "It is short.", {"one": 0.75}, 0.7)),
    1, (CheckedCase("one", "check", 4, OLD, NEW),), SMALLER,
)  # fmt: skip


@dataclass
class World:
    """An improver that works until `go` is set."""

    after: int = 1
    go: asyncio.Event = field(default_factory=asyncio.Event)

    @asynccontextmanager
    async def make(self, order: Order) -> AsyncIterator[Any]:
        world = self

        class Improver:
            async def improve(self, texts: Mapping[str, str], progress: Any) -> Verdict:
                await progress(replace(DONE, step="learn", round=4, best=None, checked=(),
                                       verdict=None))  # fmt: skip
                await world.go.wait()
                await progress(DONE)
                return SMALLER

        yield Improver()


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
async def client(
    deps: AppDeps, meridian_store: MeridianStore, world: World
) -> AsyncIterator[httpx.AsyncClient]:
    improvements = Improvements(
        ImprovementTable(meridian_store),
        PromptVersions(PromptVersionTable(meridian_store)),
        world.make,
        lambda: ImprovementSettings(world.after, 7),
    )
    transport = httpx.ASGITransport(app=make_app(replace(deps, improvements=improvements)))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    await improvements.aclose()


async def shown(client: httpx.AsyncClient, state: str, step: str) -> dict[str, Any]:
    """The newest improvement, when it is in this state and step."""
    async with asyncio.timeout(10):
        while True:
            body = (await client.get(URL)).json()
            [one, *_] = body["improvements"]
            if (one["state"], one["report"]["step"], one["report"]["round"] > 0) == (
                state, step, True,
            ):  # fmt: skip
                return dict(one)
            await asyncio.sleep(0.01)


async def test_the_readiness_and_the_reason_of_a_refused_start(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, world: World
) -> None:
    await judged(deps, meridian_store)
    world.after = 2
    done = await client.get(f"{URL}/readiness")
    assert (done.status_code, done.json()) == (
        200,
        {"ready": False, "reviews": 1, "needed": 2, "bad": 1, "rounds": 7, "running": None},
    )
    refused = await client.post(STARTS)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "1 of 2 new reviews are judged"
    world.after = 1
    assert (await client.get(f"{URL}/readiness")).json()["ready"] is True


async def test_an_improvement_from_its_start_to_its_result(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, world: World
) -> None:
    await judged(deps, meridian_store)
    started = await client.post(STARTS)
    assert started.status_code == 201, started.text
    running = await shown(client, "running", "learn")
    assert running["id"] == started.json()["id"]
    assert (running["best_texts"], running["report"]["checked"]) == (None, [])
    now = (await client.get(f"{URL}/readiness")).json()
    assert now["running"] == {"step": "learn", "round": 4, "rounds": 7}
    second = await client.post(STARTS)
    assert (second.status_code, second.json()["detail"]) == (409, "An improvement runs already")

    world.go.set()
    ended = await shown(client, "ended", "check")
    assert (ended["outcome"], ended["error"], ended["rounds"]) == ("smaller-gain", None, 7)
    assert (ended["start_texts"], ended["best_texts"]) == (TEXTS, BETTER)
    assert ended["ended_at"] > ended["started_at"]
    report = ended["report"]
    assert report["verdict"]["reasons"] == ["It had 20% fewer."]
    assert report["tried"][1] == {"why": "It is short.", "scores": {"one": 0.75}, "repeated": 0.7}
    [case] = report["checked"]
    assert (case["case"], case["use"], case["defects"]) == ("one", "check", 4)
    assert (case["old"]["bad"], case["new"]["bad"], case["new"]["refused"]) == (3.0, 2.0, 1)
    # it used the reviews up, and its text waits for the owner
    assert (await client.get(f"{URL}/readiness")).json()["reviews"] == 0
    again = await client.post(STARTS)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "A new text waits for your decision",
    )


async def test_the_page_has_the_version_in_use_and_the_newest_improvement_first(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    body = (await client.get(URL)).json()
    [version] = [p.version for p in active_prompts() if p.name == "review-system"]
    assert (body["version"], body["improvements"]) == (version, [])
    assert body["readiness"]["reviews"] == 0
    await judged(deps, meridian_store)
    ids = []
    for _ in range(2):
        ids.append((await client.post(STARTS)).json()["id"])
        await client.post(f"{STARTS}/{ids[-1]}/stop")
    assert [one["id"] for one in (await client.get(URL)).json()["improvements"]] == ids[::-1]


async def test_stop_and_its_refusals(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    await judged(deps, meridian_store)
    found = (await client.post(STARTS)).json()["id"]
    await shown(client, "running", "learn")
    assert (await client.post(f"{STARTS}/{found}/stop")).status_code == 204
    stopped = await shown(client, "stopped", "learn")
    assert (stopped["outcome"], len(stopped["report"]["tried"])) == (None, 2)
    again = await client.post(f"{STARTS}/{found}/stop")
    assert (again.status_code, again.json()["detail"]) == (409, "The improvement does not run")
    assert (await client.post(f"{STARTS}/{uuid4()}/stop")).status_code == 404
