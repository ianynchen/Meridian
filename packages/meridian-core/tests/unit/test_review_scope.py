"""The review scope by code (design-review-loop §4): full or narrow, from the runs, the open
review requests and the items."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from meridian.application.assistants.review import review_scope
from meridian.application.authoring.examples import EXAMPLE_CLASS
from meridian.application.ports import ReviewRequestRow, RunRow, ThreadRow

T0 = datetime(2026, 11, 27, tzinfo=UTC)
DOC = uuid4()


def review(scope: str | None, new_blocking: int = 0, at: datetime = T0) -> RunRow:
    usage: dict[str, object] = {"new_blocking": new_blocking}
    if scope is not None:
        usage["review_scope"] = scope
    return RunRow(
        id=uuid4(), document_id=DOC, verb="review", base_revision_id=uuid4(),
        state="succeeded", reason=None, attempts=1, usage=usage, started_at=at,
        ended_at=at + timedelta(minutes=1),
    )  # fmt: skip


def request(reason: str, *, open_: bool = True) -> ReviewRequestRow:
    return ReviewRequestRow(
        id=uuid4(), document_id=DOC, revision_id=uuid4(), reason=reason, thread_id=None,
        requested_at=T0, completed_at=None if open_ else T0, completed_by=None if open_ else "e",
    )  # fmt: skip


def item(severity: str, at: datetime) -> ThreadRow:
    return ThreadRow(
        id=uuid4(), document_id=DOC, block_id="blk-1", kind="finding", severity=severity,
        class_=None, raised_against=None, state="open", state_reason=None,
        raised_on_proposal=None, raised_on_revision=None, decided_on_revision=None,
        anchor_meta={}, created_at=at, reopened_at=None, reopened_reason=None,
    )  # fmt: skip


LATER = T0 + timedelta(hours=1)


def test_no_full_review_yet_is_full() -> None:
    assert review_scope([], [], []) == "full"


def test_a_failed_full_review_does_not_count() -> None:
    failed = replace(review("full"), state="failed", reason="x")
    assert review_scope([failed], [], []) == "full"


def test_after_a_clean_full_review_is_narrow() -> None:
    assert review_scope([review("full")], [], [item("advisory", LATER)]) == "narrow"


def test_a_review_before_the_scope_was_stored_was_full() -> None:
    assert review_scope([review(None)], [], []) == "narrow"


def test_after_a_clean_narrow_review_is_narrow() -> None:
    runs = [review("narrow", at=LATER), review("full")]  # newest first, as `runs_for`
    assert review_scope(runs, [request("save")], [item("advisory", LATER)]) == "narrow"


def test_a_full_request_is_full() -> None:
    assert review_scope([review("full")], [request("full")], []) == "full"
    assert review_scope([review("full")], [request("full", open_=False)], []) == "narrow"


def test_a_parent_changed_request_is_full() -> None:
    assert review_scope([review("full")], [request("parent_changed")], []) == "full"


def test_a_blocking_item_since_the_full_review_is_full() -> None:
    runs = [review("narrow", at=LATER), review("full")]
    # raised by an answer run after the full review
    assert review_scope(runs, [], [item("blocking", LATER)]) == "full"
    assert review_scope(runs, [], [item("blocking", T0 - timedelta(hours=1))]) == "narrow"


def test_a_surprising_example_does_not_make_the_next_review_full() -> None:
    example = replace(item("blocking", LATER), class_=EXAMPLE_CLASS)
    assert review_scope([review("full")], [], [example]) == "narrow"
    assert review_scope([review("full")], [], [example, item("blocking", LATER)]) == "full"


def test_a_full_review_with_new_blocking_is_full() -> None:
    assert review_scope([review("full", new_blocking=2)], [], []) == "full"


def test_a_blocking_item_reopened_since_the_full_review_is_full() -> None:
    earlier = item("blocking", T0 - timedelta(hours=1))
    reopened = replace(earlier, reopened_at=LATER)
    assert review_scope([review("full")], [], [earlier]) == "narrow"
    assert review_scope([review("full")], [], [reopened]) == "full"
