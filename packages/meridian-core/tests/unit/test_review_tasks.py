"""The shared state of a review run's tasks (`_REVIEW_TASKS`): the items that code adds keep
their places for the rating pass and the explain session."""

from typing import cast

from meridian.application.assistants.engine import AgentSession
from meridian.application.assistants.runner import _Turn


def test_added_items_keep_the_indexes_to_rate_and_to_explain() -> None:
    turn = _Turn({"new_items": [{"note": "a"}, {"note": "b"}]}, 1, {}, cast(AgentSession, None))

    turn.add([{"note": "code"}])  # not rated, not explained
    turn.add([{"note": "c"}, {"note": "d"}], rate=[1], explain=True)

    assert [i["note"] for i in turn.items] == ["a", "b", "code", "c", "d"]
    assert turn.rate_at == [4]
    assert turn.explain_at == [3, 4]
