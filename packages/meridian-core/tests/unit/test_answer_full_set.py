"""The full set of an answer run (spec §1 rules 1-3) and its scope check `answer-unseen`."""

from datetime import UTC, datetime
from uuid import uuid4

from docmodel_fixtures import lltdd_fixture, tdd_fixture

from meridian.application.assistants.runner import _answer_full_set, _unseen
from meridian.application.assistants.sessions import _named
from meridian.application.docmodel import item_graph, load_declaration
from meridian.application.ports import ThreadMessageRow, ThreadRow
from meridian.domain.authoring import StoredContent

DECL = load_declaration()
NOW = datetime(2026, 11, 27, tzinfo=UTC)


def thread(block: str) -> ThreadRow:
    return ThreadRow(
        id=uuid4(), document_id=uuid4(), block_id=block, kind="question", severity="blocking",
        class_=None, raised_against=None, state="open", state_reason=None,
        raised_on_proposal=None, raised_on_revision=None, decided_on_revision=None,
        anchor_meta={}, created_at=NOW, reopened_at=None, reopened_reason=None,
    )  # fmt: skip


def message(t: ThreadRow, body: str) -> ThreadMessageRow:
    return ThreadMessageRow(
        id=uuid4(), thread_id=t.id, body=body, author="operator", created_at=NOW
    )


def with_risks() -> StoredContent:
    """The fixture with a Risks section (no item ids) and its header block `hdr-risks`."""
    base = lltdd_fixture()
    risks = tuple(
        {"risk": f"r{n}", "mitigation": "m", "block_id": f"blk-risk-{n}", "authored_by": "agent:x"}
        for n in (1, 2)
    )
    return base.model_copy(
        update={
            "section_headers": {"risks": "hdr-risks", "error-handling": "hdr-eh"},
            "structured": {**base.structured, "risks": risks},
        }
    )


def test_full_set_holds_the_block_its_named_items_and_one_hop():
    s = lltdd_fixture()
    ancestors = {"tdd": tdd_fixture()}
    g = item_graph(DECL, s, ancestors)
    t = thread("blk-EH-PRI4-17")
    other = thread("blk-IS-PRI4-53")
    messages = [
        message(t, "Which error?"),
        message(t, "As CD-PRI4-02 says."),
        message(other, "CON-PRI-06 is not this item's"),  # another item's message
    ]
    full = _answer_full_set(g, s, t, messages)
    # the block; CD-PRI4-02 named in a reply; one hop: IS-PRI4-53 names both, CD names CON-PRI-05
    assert full == {"blk-EH-PRI4-17", "blk-CD-PRI4-02", "blk-IS-PRI4-53", "blk-CON-PRI-05"}


def test_the_ancestor_parts_also_hold_the_blocks_the_full_set_names():
    s = lltdd_fixture()
    g = item_graph(DECL, s, {"tdd": tdd_fixture()})
    full = _answer_full_set(g, s, thread("blk-IS-PRI4-53"), [])
    assert "blk-CON-PRI-05" not in full  # two hops: IS-PRI4-53 -> CD-PRI4-02 -> CON-PRI-05
    assert _named(g, full) == full | {"blk-CON-PRI-05"}


def test_a_block_id_in_the_messages_is_in_the_full_set():
    s = with_risks()
    g = item_graph(DECL, s, {})
    t = thread("blk-EH-PRI4-17")
    full = _answer_full_set(g, s, t, [message(t, "See blk-risk-2.")])
    assert "blk-risk-2" in full
    assert "blk-risk-1" not in full


def test_full_set_of_a_header_item_is_the_whole_section():  # Risks, no item ids
    s = with_risks()
    g = item_graph(DECL, s, {})
    full = _answer_full_set(g, s, thread("hdr-risks"), [])
    assert full >= {"hdr-risks", "blk-risk-1", "blk-risk-2"}
    assert "blk-EH-PRI4-17" not in full


def change(action: str, block: str | None) -> dict[str, object]:
    return {"section": "error-handling", "action": action, "block_id": block, "after": None}


def test_a_replace_or_delete_outside_the_allowed_set_is_answer_unseen():
    findings = _unseen(
        [change("replace", "blk-a"), change("delete", "blk-b"), change("replace", "blk-ok")],
        {"blk-ok"},
    )
    assert [(f.code, f.message) for f in findings] == [
        ("answer-unseen", "read blk-a with read_items before you change it"),
        ("answer-unseen", "read blk-b with read_items before you change it"),
    ]


def test_an_insert_may_go_after_any_block():
    assert _unseen([{**change("insert", None), "after": "blk-a"}], set()) == []


def test_answer_unseen_names_the_item_id_when_the_block_has_one():
    findings = _unseen(
        [change("replace", "blk-a"), change("delete", "blk-b")], set(), {"blk-a": "DD-PRI4-17"}
    )
    assert [f.message for f in findings] == [
        "read DD-PRI4-17 with read_items before you change it",
        "read blk-b with read_items before you change it",
    ]
