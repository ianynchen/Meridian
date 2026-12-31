"""The links to the tests of earlier scenarios with the real store and documents (MERIDIAN-294)."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from test_development_store import new_run
from test_integration_plan_checks import (  # noqa: F401
    Integration,
    design,
    latest,
    reviewed_all,
)
from test_low_level_state import C1, edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.development.earlierlinks import links_of
from meridian.application.development.ports import NewEvent
from meridian.application.docmodel import load_declaration


async def merged(store: MeridianStore, tdd: UUID, plan: UUID, scenario: str, repo: UUID) -> None:
    [run] = await store.start_development(tdd, 1, [replace(new_run(W1, plan), repo_id=repo)])
    report = {"tests": [{"scenario": scenario, "path": "t.py", "name": "t", "command": "c"}]}
    assert await store.change_run(
        run.id, "waiting", "merged", NewEvent("meridian", "merged"),
        report=report, merged_at=datetime(2026, 12, 1, tzinfo=UTC),
    )  # fmt: skip


async def test_the_links_read_the_latest_ratified_text_of_each_document(
    design: Integration,  # noqa: F811
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    store, repo = meridian_store, uuid4()
    low = design.low[C1]
    scenario = str((await latest(store, low)).structured["integration-scenarios"][0]["id"])
    system = str((await latest(store, design.plan)).structured["system-scenarios"][0]["id"])
    await reviewed_all(service, design.plan)
    await ratify(service, store, design.plan)
    await merged(store, design.tdd, design.api_plan, scenario, repo)
    await merged(store, design.tdd, design.plan, system, repo)

    async def links() -> dict[UUID, str]:
        run: Any = SimpleNamespace(plan_id=design.api_plan, repo_id=repo, started_at=None)
        found = await links_of(store, service, load_declaration(), run, [], before=None)
        return {link.document_id: link.text for link in found}

    first = await links()
    assert set(first) == {low, design.plan}
    await edit(service, store, low, "integration-scenarios", 0, expected="A new rule.")
    assert await links() == first  # not ratified
    await ratify(service, store, low)
    assert "expected: A new rule." in (await links())[low]
