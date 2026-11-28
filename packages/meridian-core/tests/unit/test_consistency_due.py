"""When the consistency pass runs (consistency-pass §4.1): a succeeded review, a changed block
since it, and no consistency run started since that review."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from meridian.application.assistants.runner import consistency_due
from meridian.application.ports import RunRow

T0 = datetime(2026, 11, 27, tzinfo=UTC)
DOC = uuid4()
CHANGED = frozenset({"blk-1"})


def run(verb: str, at: datetime = T0, state: str = "succeeded") -> RunRow:
    return RunRow(
        id=uuid4(), document_id=DOC, verb=verb, base_revision_id=uuid4(),
        state=state, reason=None, attempts=1, usage={"review_scope": "narrow"}, started_at=at,
        ended_at=at + timedelta(minutes=1),
    )  # fmt: skip


def test_no_review_is_not_due() -> None:
    assert not consistency_due([run("builder")], CHANGED)
    assert not consistency_due([replace(run("review"), state="failed")], CHANGED)


def test_no_change_is_not_due() -> None:
    assert not consistency_due([run("review")], frozenset())


def test_a_pass_since_the_review_is_not_due() -> None:
    later = T0 + timedelta(hours=1)
    assert not consistency_due([run("consistency", later, "failed"), run("review")], CHANGED)


def test_a_change_after_a_narrow_review_is_due() -> None:
    earlier = T0 - timedelta(hours=1)
    assert consistency_due([run("review"), run("consistency", earlier)], CHANGED)


def test_a_parent_change_alone_is_due() -> None:
    """MERIDIAN-90 (consistency-pass §7.3): the child is unchanged, its parent changed."""
    assert consistency_due([run("review")], frozenset(), frozenset({"tdd-blk-1"}))
    later = T0 + timedelta(hours=1)
    assert not consistency_due(
        [run("consistency", later), run("review")], frozenset(), frozenset({"tdd-blk-1"})
    )
