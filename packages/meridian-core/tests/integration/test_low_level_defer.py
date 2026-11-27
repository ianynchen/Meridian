"""A blocking item of a low-level TDD is answered or rejected, never deferred (slice 3)."""

from uuid import UUID

import pytest
from test_design_round import decided_tdd
from test_low_level_design_runner import QUESTION, low_level, runner, suggest

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import can_defer
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def test_can_defer_is_false_only_for_a_blocking_low_level_item():
    assert not can_defer("low-level-tdd", "blocking")
    assert can_defer("low-level-tdd", "advisory")
    assert can_defer("low-level-tdd", None)
    assert can_defer("tdd", "blocking")


async def test_a_blocking_low_level_item_is_not_deferred_but_an_advisory_one_is(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    advisory = {**QUESTION, "rating": "advisory"}
    _, runs = runner(service, suggest(items=[QUESTION, advisory]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    by_rating = {t.severity: t for t in await service.threads(low_id)}
    with pytest.raises(ValueError, match="answered or rejected, not deferred"):
        await service.defer_item(by_rating["blocking"].id, "Later.", operator())
    await service.defer_item(by_rating["advisory"].id, "Later.", operator())
    states = {t.severity: t.state for t in await service.threads(low_id)}
    assert states == {"blocking": "open", "advisory": "deferred"}


async def test_a_blocking_tdd_item_can_still_be_deferred(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, (q,) = await decided_tdd(service, meridian_store, "Which queue?")
    await service.defer_item(UUID(q), "Later.", operator())
    (thread,) = await service.threads(tdd_id)
    assert (thread.severity, thread.state) == ("blocking", "deferred")
