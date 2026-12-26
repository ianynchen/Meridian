"""The improvements of the review prompt over HTTP (MERIDIAN-259)."""

import asyncio
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from test_review_quality_api import judged

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.prompt_versions import PromptVersionTable
from meridian.application.assistants import prompts
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    part_texts,
    review_file_version,
    use_version,
)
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
CHOOSE = f"{URL}/version"
FILE = review_file_version()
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
    automatic: bool = False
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


@pytest.fixture(autouse=True)
def file_in_use() -> Iterator[None]:
    yield
    use_version(None)  # an approval is for the whole process


@pytest.fixture
async def client(
    deps: AppDeps, meridian_store: MeridianStore, world: World
) -> AsyncIterator[httpx.AsyncClient]:
    versions = PromptVersions(PromptVersionTable(meridian_store))
    improvements = Improvements(
        ImprovementTable(meridian_store),
        versions,
        world.make,
        lambda: ImprovementSettings(world.after, 7, world.automatic),
    )
    wired = replace(deps, improvements=improvements, prompt_versions=versions)
    transport = httpx.ASGITransport(app=make_app(wired))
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
        {
            "ready": False,
            "reviews": 1,
            "needed": 2,
            "bad": 1,
            "rounds": 7,
            "running": None,
            "offer": None,
            "automatic": False,
        },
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
    assert (body["version"], body["improvements"]) == (FILE, [])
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


async def offered(
    client: httpx.AsyncClient, deps: AppDeps, store: MeridianStore, world: World
) -> str:
    """The id of an improvement whose better text waits for the owner."""
    await judged(deps, store)
    found = (await client.post(STARTS)).json()["id"]
    world.go.set()
    await shown(client, "ended", "check")
    return str(found)


async def page(client: httpx.AsyncClient) -> dict[str, Any]:
    return dict((await client.get(URL)).json())


def in_use(body: Mapping[str, Any]) -> list[tuple[int, str | None, bool, bool]]:
    return [(v["version"], v["improvement_id"], v["in_use"], v["usable"]) for v in body["versions"]]


def answer(done: httpx.Response) -> tuple[int, str]:
    return done.status_code, done.json()["detail"]


async def test_the_owner_approves_the_offer_one_time(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, world: World
) -> None:
    found = await offered(client, deps, meridian_store, world)
    before = await page(client)
    assert before["readiness"]["offer"] == found
    assert (await client.get(f"{URL}/readiness")).json()["offer"] == found
    assert (before["version"], before["left"], in_use(before)) == (
        FILE, False, [(FILE, None, True, True)],
    )  # fmt: skip
    [one] = before["improvements"]
    assert [one[k] for k in ("decision", "decided_at", "decision_reason", "version")] == [None] * 4

    done = await client.post(f"{STARTS}/{found}/approve")
    assert (done.status_code, done.json()) == (200, {"version": FILE + 1})
    again = await client.post(f"{STARTS}/{found}/approve")
    assert answer(again) == (409, "This text has a decision already")
    assert (await client.post(f"{STARTS}/{uuid4()}/approve")).status_code == 404

    after = await page(client)
    assert (after["readiness"]["offer"], after["version"]) == (None, FILE + 1)
    assert in_use(after) == [(FILE + 1, found, True, True), (FILE, None, False, True)]
    newest = after["versions"][0]
    assert newest["decided_by"] == deps.operator.as_str() and newest["decided_at"]
    [one] = after["improvements"]
    assert (one["decision"], one["decision_reason"], one["version"]) == ("approved", None, FILE + 1)
    assert one["decided_at"] == newest["decided_at"]


async def test_a_refusal_needs_a_reason(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, world: World
) -> None:
    found = await offered(client, deps, meridian_store, world)
    refuse = f"{STARTS}/{found}/refuse"
    for blank in ("", "  \n ", "x" * 2001):
        assert (await client.post(refuse, json={"reason": blank})).status_code == 422, blank
    unknown = await client.post(f"{STARTS}/{uuid4()}/refuse", json={"reason": "No."})
    assert unknown.status_code == 404
    assert (await client.post(refuse, json={"reason": " Too short. "})).status_code == 204
    again = await client.post(refuse, json={"reason": "No."})
    assert answer(again) == (409, "This text has a decision already")
    body = await page(client)
    [one] = body["improvements"]
    assert (one["decision"], one["decision_reason"]) == ("refused", "Too short.")
    assert (body["readiness"]["offer"], body["version"]) == (None, FILE)
    unapproved = await client.post(CHOOSE, json={"improvement_id": found})
    assert answer(unapproved) == (409, "This text is not approved")


async def test_the_owner_chooses_the_version(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, world: World
) -> None:
    found = await offered(client, deps, meridian_store, world)
    await client.post(f"{STARTS}/{found}/approve")
    for choice, version in ((None, FILE), (found, FILE + 1)):
        done = await client.post(CHOOSE, json={"improvement_id": choice})
        assert done.status_code == 204, done.text
        body = await page(client)
        assert body["version"] == version
        assert [v["improvement_id"] for v in body["versions"] if v["in_use"]] == [choice]
    unknown = await client.post(CHOOSE, json={"improvement_id": str(uuid4())})
    assert unknown.status_code == 404
    assert (await client.post(CHOOSE, json={})).status_code == 422  # not the file by mistake


async def test_the_page_says_when_an_update_left_the_chosen_text(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    found = await offered(client, deps, meridian_store, world)
    await client.post(f"{STARTS}/{found}/approve")
    load = prompts._load

    def updated(name: str) -> prompts.PromptFile:
        file = load(name)
        if name != "review-find.md":
            return file
        return file._replace(body="Updated.", digest="updated")

    monkeypatch.setattr(prompts, "_load", updated)
    use_version(None)  # Meridian starts again
    body = await page(client)
    assert (body["left"], body["version"]) == (True, FILE)
    assert in_use(body) == [(FILE + 1, found, False, False), (FILE, None, True, True)]
    refused = await client.post(CHOOSE, json={"improvement_id": str(UUID(found))})
    assert refused.status_code == 409


async def test_the_readiness_says_that_meridian_starts_by_itself(
    client: httpx.AsyncClient, world: World
) -> None:
    world.automatic = True
    assert (await client.get(f"{URL}/readiness")).json()["automatic"] is True
    assert (await page(client))["readiness"]["automatic"] is True
