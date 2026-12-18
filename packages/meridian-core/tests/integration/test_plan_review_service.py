"""The review of all plans is its own service, with no `AuthoringService` (MERIDIAN-213)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import pytest
from test_integration_plan_checks import Integration, design  # noqa: F401 (fixture)
from test_low_level_state import service  # noqa: F401 (fixture)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, DocumentReads
from meridian.application.authoring.plan_review import PlanReviewService
from meridian.application.docmodel import load_declaration

PLAN_REVIEW_METHODS = (
    "tdd_item_homes",
    "review_sources",
    "system_review_status",
    "store_system_review",
    "system_review_threads",
)


async def test_the_plan_review_service_works_with_no_authoring_service(
    meridian_store: MeridianStore, design: Integration
) -> None:
    reviews = PlanReviewService(DocumentReads(meridian_store), meridian_store, load_declaration())

    assert (await reviews.system_review_status(design.plan)).last is None
    assert design.tdd in await reviews.review_sources(design.tdd)


@pytest.mark.parametrize("name", PLAN_REVIEW_METHODS)
def test_the_core_has_no_plan_review_method(name: str) -> None:
    assert not hasattr(AuthoringService, name)
