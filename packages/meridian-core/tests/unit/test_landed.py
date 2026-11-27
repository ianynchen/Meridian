"""The fix-landed check of a narrow re-check (design-review-loop §4): each accepted answer
fix still holds in the latest revision, unless a later accepted suggestion changed the same
field."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from docmodel_fixtures import lltdd_fixture

from meridian.application.assistants.landed import unlanded
from meridian.application.docmodel import load_declaration
from meridian.application.ports import SuggestionRow, ThreadRow

RULES = load_declaration().normalization
T0 = datetime(2026, 11, 27, tzinfo=UTC)
DOC = uuid4()
EH = {"name": "eh", "failure": "f", "handling": "Retry twice."}
#: The revision every fix of these tests read.
BASE_ID = uuid4()


def suggestion(*changes: dict[str, Any], at: datetime = T0) -> SuggestionRow:
    return SuggestionRow(
        id=uuid4(), document_id=DOC, run_id=uuid4(), base_revision_id=BASE_ID, ordinal=1,
        reason="r", changes=list(changes), read_hashes={}, state="accepted", state_reason=None,
        accepted_revision_id=uuid4(), created_at=at, decided_at=at,
    )  # fmt: skip


def thread(severity: str = "advisory") -> ThreadRow:
    return ThreadRow(
        id=uuid4(), document_id=DOC, block_id="blk-EH-PRI4-17", kind="finding",
        severity=severity, class_="weak", raised_against=None, state="open", state_reason=None,
        raised_on_proposal=None, raised_on_revision=None, decided_on_revision=None,
        anchor_meta={}, created_at=T0, reopened_at=None, reopened_reason=None,
    )  # fmt: skip


def replace_eh(handling: str) -> dict[str, Any]:
    return {"section": "error-handling", "action": "replace", "block_id": "blk-EH-PRI4-17",
            "item": {**EH, "handling": handling}}  # fmt: skip


def with_handling(handling: str, **other: str) -> Any:
    stored = lltdd_fixture()
    [eh] = stored.structured["error-handling"]
    return stored.model_copy(
        update={
            "structured": {
                **stored.structured,
                "error-handling": ({**eh, **EH, "handling": handling, **other},),
            }
        }
    )


def check(fixes: list[Any], later: list[SuggestionRow], latest: Any) -> list[Any]:
    """`unlanded` with the fixes based on a revision whose handling was "Old."."""
    return unlanded(fixes, later, latest, {BASE_ID: with_handling("Old.")}, RULES)


def test_a_fix_that_holds_is_not_reported():
    fix = (suggestion(replace_eh("Retry  twice.")), thread())
    assert check([fix], [], with_handling("Retry twice.")) == []


def test_a_cite_that_meridian_attached_after_the_fix_is_not_a_change():
    """design-review-loop §6: a true claim's marker lands after the sentence of the fix."""
    fix = (suggestion(replace_eh("Retry twice. Then alert.")), thread())
    attached = "Retry twice. [evidence: github.com/a/b@1234567:x.py#L1] Then alert."
    assert check([fix], [], with_handling(attached)) == []


def test_a_field_changed_by_a_later_hand_save_did_not_land():
    answered = thread("blocking")
    fix = (suggestion(replace_eh("Retry twice.")), answered)

    [item] = check([fix], [], with_handling("Give up."))

    assert (item.rating, item.class_, item.section, item.item) == (
        "blocking", "missing", "error-handling", "EH-PRI4-17",
    )  # fmt: skip
    assert item.note == (
        f"the fix of item {answered.id} did not land: EH-PRI4-17 handling changed after it"
    )


def test_a_field_changed_by_a_later_accepted_fix_is_not_reported():
    fix = (suggestion(replace_eh("Retry twice.")), thread())
    later = suggestion(replace_eh("Give up."), at=T0 + timedelta(hours=1))

    assert check([fix], [later], with_handling("Give up.")) == []


def test_an_earlier_accepted_fix_does_not_excuse_a_change():
    fix = (suggestion(replace_eh("Retry twice.")), thread())
    earlier = suggestion(replace_eh("Give up."), at=T0 - timedelta(hours=1))

    assert len(check([fix], [earlier], with_handling("Give up."))) == 1


def test_a_deleted_block_that_came_back_did_not_land():
    answered = thread()
    delete = {"section": "error-handling", "action": "delete", "block_id": "blk-EH-PRI4-17"}

    [item] = check([(suggestion(delete), answered)], [], lltdd_fixture())

    assert (item.rating, item.item) == ("advisory", "EH-PRI4-17")
    assert item.note == f"the fix of item {answered.id} did not land: EH-PRI4-17 came back after it"


def test_a_hand_edit_of_a_field_the_fix_did_not_change_is_not_reported():
    """The replace gives every field; only `handling` differs from the revision it read."""
    fix = (suggestion(replace_eh("Retry twice.")), thread())
    assert check([fix], [], with_handling("Retry twice.", name="eh2")) == []


def test_inserted_items_that_are_gone_are_one_finding_by_their_first_text():
    inserts = [
        {"section": "error-handling", "action": "insert", "after": None,
         "item": {"label": f"NEW-{n}", "name": name, "failure": "t", "handling": "h"}}
        for n, name in ((1, "timeout"), (2, "lag"))
    ]  # fmt: skip
    answered = thread()

    [item] = check([(suggestion(*inserts), answered)], [], lltdd_fixture())

    assert (item.section, item.item) == ("error-handling", None)
    assert item.note == (
        f'the fix of item {answered.id} did not land: the inserted items "timeout", "lag" are gone'
    )


def test_one_inserted_item_that_is_gone_is_named_alone():
    insert = {"section": "error-handling", "action": "insert", "after": None,
              "item": {"label": "NEW-1", "name": "timeout", "failure": "t", "handling": "h"}}  # fmt: skip
    answered = thread()

    [item] = check([(suggestion(insert), answered)], [], lltdd_fixture())

    assert item.note == (
        f'the fix of item {answered.id} did not land: the inserted item "timeout" is gone'
    )
