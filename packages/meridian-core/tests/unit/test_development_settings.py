import pytest

from meridian.application.development.settings import next_tier, reviewer_tier


@pytest.mark.parametrize(
    ("tier", "reviewer", "bumped"),
    [
        ("small", "standard", "standard"),
        ("standard", "complex", "complex"),
        ("complex", "complex", "complex"),
    ],
)
def test_the_reviewer_is_one_tier_up_never_below_sonnet(tier, reviewer, bumped) -> None:  # type: ignore[no-untyped-def]
    assert (reviewer_tier(tier), next_tier(tier)) == (reviewer, bumped)
