"""The open items of a document that wait for the owner."""

import pytest

from meridian.application.authoring.content import open_items


@pytest.mark.parametrize(
    ("version", "expected"),
    [(None, 2), (15, 2), (13, 3), (1, 3)],  # `major` gates only before v15
)
def test_the_declaration_of_the_latest_revision_says_what_gates(
    version: int | None, expected: int
) -> None:
    items = [
        ("blocking", "recommendation"), ("major", "recommendation"),
        ("advisory", "recommendation"), ("advisory", "question"), (None, "assumption"),
    ]  # fmt: skip
    assert open_items(version, items) == expected
