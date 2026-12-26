"""The text that was in use before Meridian changed is the first proposal (MERIDIAN-260)."""

from collections.abc import Mapping, Sequence

import pytest
from test_improver import CASES, START, Proposer, Reviews, by_rule, improve

from meridian.application.improvement.improver import Limits
from meridian.application.improvement.score import Fault
from meridian.application.improvement.stored_first import StoredFirst

FAULTS: Mapping[str, Sequence[Fault]] = {}


def stored(first: Mapping[str, str], *answers: str) -> StoredFirst:
    return StoredFirst(first, Proposer(*answers), START, CASES)


async def test_the_stored_text_is_tried_in_round_1_and_then_the_agent_writes() -> None:
    proposer = stored({"part.md": "old"}, "better")
    _, told = await improve(Reviews(by_rule), proposer, Limits(rounds=2, repeats=1, runs=1))
    _, first, second = told[-1].tried
    assert (first.texts, first.why) == (
        {"part.md": "old"}, "The text that was in use before Meridian changed.",
    )  # fmt: skip
    assert second.texts == {"part.md": "better"}


@pytest.mark.parametrize(
    "first",
    [
        START,
        {"part.md": "much too long"},
        {"part.md": " "},
        {"gone.md": "old"},  # the part has another name now
    ],
)
async def test_a_stored_text_that_cannot_be_tried_is_left_out(first: Mapping[str, str]) -> None:
    got = await stored(first, "new").propose(START, FAULTS)
    assert got.texts == {"part.md": "new"}


async def test_a_part_that_the_prompt_no_longer_has_goes() -> None:
    got = await stored({"part.md": "old", "gone.md": "x"}).propose(START, FAULTS)
    assert got.texts == {"part.md": "old"}
