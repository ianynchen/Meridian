"""The change list: ops, first-draft build and the block diff (spec §2, §4)."""

from collections.abc import Callable
from itertools import count

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import check_document, parse_declaration
from meridian.domain.authoring import StoredContent, normalize_markdown
from meridian.domain.authoring.changes import (
    BlockChange,
    DeleteBlock,
    IllegalOp,
    InsertAfter,
    ReplaceBlock,
    UnknownBlock,
    apply_changes,
    build_first_draft,
    diff,
    successors,
)
from meridian.domain.docmodel import ReviewItem
from meridian.domain.docmodel.content import NarrativeBlock

D = parse_declaration(SYNTHETIC)
RULES = D.normalization


def minter() -> Callable[[], str]:
    numbers = count(1)
    return lambda: f"n{next(numbers)}"


def block(block_id: str, markdown: str, by: str = "agent:x") -> NarrativeBlock:
    return NarrativeBlock(
        block_id=block_id,
        markdown=markdown,
        text=normalize_markdown(markdown, RULES),
        authored_by=by,
    )


def base() -> StoredContent:
    return StoredContent(
        document_type="saga",
        prefix="AB",
        document_header="h-doc",
        section_headers={"preface": "h-pre", "heroes": "h-her"},
        narrative={"preface": (block("p1", "One."), block("p2", "Two."), block("p3", "Three."))},
        structured={
            "heroes": (
                {"block_id": "i1", "authored_by": "agent:x", "id": "HERO-AB-001", "name": "Ash"},
                {"block_id": "i2", "authored_by": "agent:x", "id": "HERO-AB-002", "name": "Birch"},
            )
        },
    )


def apply(*ops: object, author: str = "human:y") -> StoredContent:
    return apply_changes(base(), ops, author, declaration=D, mint=minter())  # type: ignore[arg-type]


def ids(stored: StoredContent, section: str = "preface") -> list[str | None]:
    return [b.block_id for b in stored.narrative[section]]


def test_replace_narrative_sets_author_and_normalized_text() -> None:
    out = apply(ReplaceBlock(block_id="p2", markdown="A **new** two."))
    replaced = out.narrative["preface"][1]
    assert (replaced.block_id, replaced.markdown, replaced.text, replaced.authored_by) == (
        "p2",
        "A **new** two.",
        "A new two.",
        "human:y",
    )
    assert out.narrative["preface"][0].authored_by == "agent:x"


def test_replace_structured_swaps_fields_keeps_ids() -> None:
    out = apply(ReplaceBlock(block_id="i1", fields={"name": "Cedar"}))
    assert out.structured["heroes"][0] == {
        "block_id": "i1",
        "authored_by": "human:y",
        "id": "HERO-AB-001",
        "name": "Cedar",
    }


def test_replace_payload_must_match_the_block_kind() -> None:
    with pytest.raises(IllegalOp):
        apply(ReplaceBlock(block_id="p1", fields={"name": "x"}))
    with pytest.raises(IllegalOp):
        apply(ReplaceBlock(block_id="i1", markdown="x"))
    with pytest.raises(IllegalOp):
        apply(ReplaceBlock(block_id="p1"))
    with pytest.raises(IllegalOp):
        apply(ReplaceBlock(block_id="p1", markdown="x", fields={"a": 1}))


def test_fields_may_not_carry_block_id() -> None:
    with pytest.raises(IllegalOp, match="block_id"):
        apply(ReplaceBlock(block_id="i1", fields={"block_id": "z", "name": "x"}))
    with pytest.raises(IllegalOp, match="block_id"):
        apply(InsertAfter(section_id="heroes", after=None, fields={"block_id": "z", "name": "x"}))


def test_fields_may_carry_a_domain_id() -> None:
    out = apply(
        InsertAfter(section_id="heroes", after="i2", fields={"id": "HERO-AB-003", "name": "Elm"}),
        ReplaceBlock(block_id="i1", fields={"id": "HERO-AB-009", "name": "Ash"}),
    )
    assert out.structured["heroes"][2]["id"] == "HERO-AB-003"
    assert out.structured["heroes"][2]["block_id"] == "n1"
    assert out.structured["heroes"][0]["id"] == "HERO-AB-009"


def test_insert_after_a_block_mints_an_id() -> None:
    out = apply(InsertAfter(section_id="preface", after="p1", markdown="Between."))
    assert ids(out) == ["p1", "n1", "p2", "p3"]
    new = out.narrative["preface"][1]
    assert (new.authored_by, new.text) == ("human:y", "Between.")


def test_insert_at_section_start_and_structured() -> None:
    out = apply(
        InsertAfter(section_id="preface", after=None, markdown="First."),
        InsertAfter(section_id="heroes", after="i2", fields={"name": "Elm"}),
    )
    assert ids(out)[0] == "n1"
    last = out.structured["heroes"][-1]
    assert last["block_id"] == "n2"
    assert last["authored_by"] == "human:y"
    assert last["name"] == "Elm"


def test_insert_rejects_unknown_section_wrong_part_and_foreign_anchor() -> None:
    with pytest.raises(IllegalOp):
        apply(InsertAfter(section_id="nope", after=None, markdown="x"))
    with pytest.raises(IllegalOp):
        apply(InsertAfter(section_id="heroes", after=None, markdown="x"))
    with pytest.raises(IllegalOp):
        apply(InsertAfter(section_id="preface", after=None, fields={"name": "x"}))
    with pytest.raises(IllegalOp):
        apply(InsertAfter(section_id="preface", after="i1", markdown="x"))
    with pytest.raises(UnknownBlock):
        apply(InsertAfter(section_id="preface", after="zzz", markdown="x"))


def test_delete_removes_the_block() -> None:
    out = apply(DeleteBlock(block_id="p2"), DeleteBlock(block_id="i1"))
    assert ids(out) == ["p1", "p3"]
    assert [i["block_id"] for i in out.structured["heroes"]] == ["i2"]


def test_a_two_paragraph_replace_is_an_implicit_split() -> None:
    out = apply(ReplaceBlock(block_id="p2", markdown="Alpha.\n\nBeta."))
    assert ids(out) == ["p1", "p2", "n1", "p3"]
    assert [b.text for b in out.narrative["preface"]][1:3] == ["Alpha.", "Beta."]


def test_a_two_paragraph_insert_is_an_implicit_split() -> None:
    out = apply(InsertAfter(section_id="preface", after="p3", markdown="Alpha.\n\nBeta."))
    assert ids(out) == ["p1", "p2", "p3", "n1", "n2"]


@pytest.mark.parametrize("target", ["h-doc", "h-pre", "h-her"])
def test_header_blocks_are_untouchable(target: str) -> None:
    for op in (
        ReplaceBlock(block_id=target, markdown="x"),
        DeleteBlock(block_id=target),
        InsertAfter(section_id="preface", after=target, markdown="x"),
    ):
        with pytest.raises(IllegalOp):
            apply(op)


def test_unknown_block_names_the_op_index_and_id() -> None:
    with pytest.raises(UnknownBlock, match=r"op 2.*'ghost'"):
        apply(DeleteBlock(block_id="p1"), ReplaceBlock(block_id="ghost", markdown="x"))


def test_ops_apply_in_order_against_the_evolving_content() -> None:
    with pytest.raises(UnknownBlock, match=r"op 2.*'p2'"):
        apply(DeleteBlock(block_id="p2"), ReplaceBlock(block_id="p2", markdown="x"))
    out = apply(
        InsertAfter(section_id="preface", after="p1", markdown="New."),
        ReplaceBlock(block_id="n1", markdown="Newer."),
    )
    assert out.narrative["preface"][1].text == "Newer."


def test_the_base_is_not_mutated() -> None:
    before = base()
    apply(DeleteBlock(block_id="p1"))
    assert before == base()


def test_addresses_ride_on_every_op() -> None:
    assert ReplaceBlock(block_id="p1", markdown="x", addresses=("c1",)).addresses == ("c1",)
    assert DeleteBlock(block_id="p1").addresses == ()


PAYLOAD: dict[str, object] = {
    "narrative": {"preface": ["Why **told**.", "Because."]},
    "structured": {
        "heroes": [{"label": "H1", "name": "Ash", "epithets": ["the Old"]}],
        "deeds": [
            {
                "label": "D1",
                "hero": "H1",
                "proof": {"shape": "ritual", "omen": "a comet", "rite": "a vigil"},
            }
        ],
    },
    "review_items": [
        {"kind": "hunch", "rating": "note", "section": "heroes", "item": None, "note": "guess"}
    ],
}


def test_first_draft_mints_ids_headers_and_returns_review_items_apart() -> None:
    stored, review = build_first_draft(D, "saga", "AB", PAYLOAD, "agent:x", mint=minter())
    assert (stored.document_type, stored.prefix) == ("saga", "AB")
    assert stored.document_header == "n1"
    assert set(stored.section_headers) == {s.id for s in D.document_type("saga").sections}
    assert len(set(stored.section_headers.values())) == 5
    assert [b.markdown for b in stored.narrative["preface"]] == ["Why **told**.", "Because."]
    assert stored.narrative["preface"][0].text == "Why told."
    assert all(b.authored_by == "agent:x" for b in stored.narrative["preface"])
    hero = stored.structured["heroes"][0]
    assert hero["id"] == "HERO-AB-001"
    assert isinstance(hero["block_id"], str)
    assert hero["authored_by"] == "agent:x"
    assert len(stored.block_ids()) == 1 + 5 + 2 + 1 + 1
    assert review == (
        ReviewItem(kind="hunch", rating="note", section="heroes", item=None, note="guess"),
    )
    assert "review_items" not in stored.model_dump_json()


def test_first_draft_round_trips_check_document_clean() -> None:
    stored, _ = build_first_draft(D, "saga", "AB", PAYLOAD, "agent:x", mint=minter())
    assert check_document(D, stored.as_document_content()) == []


def test_first_draft_skips_system_sections() -> None:
    payload: dict[str, object] = {
        "structured": {"verses": [{"label": "V1", "line": "la"}]},
        "review_items": [],
    }
    stored, review = build_first_draft(D, "ballad", "AB", payload, "agent:x")
    assert set(stored.section_headers) == {"origin", "verses"}
    assert "origin" not in stored.structured
    assert stored.narrative == {}
    assert review == ()


def test_first_draft_ids_are_real_uuids_by_default() -> None:
    a, _ = build_first_draft(D, "saga", "AB", PAYLOAD, "agent:x")
    b, _ = build_first_draft(D, "saga", "AB", PAYLOAD, "agent:x")
    assert a.block_ids().isdisjoint(b.block_ids())


def test_diff_against_nothing_reports_every_block_added() -> None:
    changes = diff(None, base(), rules=RULES)
    assert {(c.block_id, c.kind) for c in changes} == {
        (i, "added") for i in ("p1", "p2", "p3", "i1", "i2")
    }
    assert {c.block_id: c.section_id for c in changes}["i1"] == "heroes"


def test_diff_of_identical_content_is_empty() -> None:
    assert diff(base(), base(), rules=RULES) == ()


def test_diff_reports_exactly_the_changed_ids() -> None:
    new = apply(
        ReplaceBlock(block_id="p1", markdown="One, changed."),
        DeleteBlock(block_id="p2"),
        InsertAfter(section_id="preface", after="p3", markdown="Four."),
        ReplaceBlock(block_id="i2", fields={"name": "Fir"}),
    )
    assert set(diff(base(), new, rules=RULES)) == {
        BlockChange(block_id="p1", section_id="preface", kind="text_changed"),
        BlockChange(block_id="p2", section_id="preface", kind="removed"),
        BlockChange(block_id="n1", section_id="preface", kind="added"),
        BlockChange(block_id="i2", section_id="heroes", kind="text_changed"),
    }


def test_diff_ignores_presentation_and_neighbouring_deletes() -> None:
    new = apply(
        ReplaceBlock(block_id="p3", markdown="**Three**."),
        DeleteBlock(block_id="p1"),
    )
    assert diff(base(), new, rules=RULES) == (
        BlockChange(block_id="p1", section_id="preface", kind="removed"),
    )


def test_diff_reports_a_reordered_block_as_moved() -> None:
    b = base()
    p1, p2, p3 = b.narrative["preface"]
    new = b.model_copy(update={"narrative": {"preface": (p2, p3, p1)}})
    assert {(c.block_id, c.kind) for c in diff(b, new, rules=RULES)} == {
        (i, "moved") for i in ("p1", "p2", "p3")
    }


def test_diff_reports_a_block_changing_section_as_moved() -> None:
    b = base()
    p1, p2, p3 = b.narrative["preface"]
    new = b.model_copy(update={"narrative": {"preface": (p2, p3), "deeds": (p1,)}})
    assert BlockChange(block_id="p1", section_id="deeds", kind="moved") in diff(b, new, rules=RULES)


def test_diff_reports_a_block_once_text_changed_wins_over_moved() -> None:
    b = base()
    _p1, p2, p3 = b.narrative["preface"]
    p1b = block("p1", "One, changed.")
    new = b.model_copy(update={"narrative": {"preface": (p2, p3, p1b)}})
    got = [c for c in diff(b, new, rules=RULES) if c.block_id == "p1"]
    assert got == [BlockChange(block_id="p1", section_id="preface", kind="text_changed")]


def test_first_draft_splits_paragraphs_and_drops_empty_ones() -> None:
    payload = {"narrative": {"preface": ["One.\n\nTwo.", "   ", "Three."]}, "review_items": []}
    stored, _ = build_first_draft(D, "saga", "AB", payload, "agent:x")
    assert [b.markdown for b in stored.narrative["preface"]] == ["One.", "Two.", "Three."]


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({"narrative": {"nope": ["x"]}}, "nope"),
        ({"structured": {"nope": []}}, "nope"),
        ({"narrative": {"heroes": ["x"]}}, "heroes"),
        ({"structured": {"preface": []}}, "preface"),
        ({"narrative": {"preface": [7]}}, "preface"),
        ({"structured": {"heroes": ["not a mapping"]}}, "heroes"),
        # a bare string is not a paragraph list: it must not become one block per letter
        ({"narrative": {"preface": "Why told."}}, "preface"),
    ],
)
def test_first_draft_rejects_payload_content_with_nowhere_to_land(
    payload: dict[str, object], match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        build_first_draft(D, "saga", "AB", {**payload, "review_items": []}, "agent:x")


def test_first_draft_rejects_content_for_a_system_section() -> None:
    payload = {"structured": {"origin": [{"hero": "HERO-AB-001"}]}, "review_items": []}
    with pytest.raises(ValueError, match="origin"):
        build_first_draft(D, "ballad", "AB", payload, "agent:x")


def ballad() -> StoredContent:
    """A ballad whose system-populated `origin` section already holds its record."""
    return StoredContent(
        document_type="ballad",
        prefix="AB",
        document_header="h-doc",
        section_headers={"origin": "h-ori", "verses": "h-ver"},
        narrative={},
        structured={
            "origin": ({"block_id": "o1", "authored_by": "system:x", "hero": "HERO-AB-001"},),
            "verses": ({"block_id": "v1", "authored_by": "agent:x", "id": "VERSE-AB-001",
                        "line": "la"},),
        },
    )  # fmt: skip


@pytest.mark.parametrize(
    "op",
    [
        InsertAfter(section_id="origin", after=None, fields={"hero": "HERO-AB-666"}),
        InsertAfter(section_id="origin", after="o1", fields={"hero": "HERO-AB-666"}),
        ReplaceBlock(block_id="o1", fields={"hero": "HERO-AB-666"}),
        DeleteBlock(block_id="o1"),
    ],
)
def test_a_change_list_never_writes_a_system_populated_section(op: object) -> None:
    """System sections are Meridian's record (an FRD's parent link): no change list may
    insert, replace or delete there, so the record can never be forged."""
    with pytest.raises(IllegalOp, match="origin"):
        apply_changes(ballad(), [op], "agent:x", declaration=D)  # type: ignore[list-item]


def test_a_change_list_still_writes_agent_sections_of_that_type() -> None:
    out = apply_changes(
        ballad(), [ReplaceBlock(block_id="v1", fields={"id": "VERSE-AB-001", "line": "lo"})],
        "agent:x", declaration=D,
    )  # fmt: skip
    assert out.structured["verses"][0]["line"] == "lo"


@pytest.mark.parametrize(
    "op",
    [
        ReplaceBlock(block_id="p2", markdown=""),
        ReplaceBlock(block_id="p2", markdown=" \n \n "),
        InsertAfter(section_id="preface", after="p1", markdown="   "),
    ],
)
def test_an_op_whose_markdown_is_blank_is_illegal(op: object) -> None:
    """A blank block passes every check and renders as a dangling marker; deleting a
    block is what `delete` is for."""
    with pytest.raises(IllegalOp, match="blank"):
        apply(op)


def test_a_deleted_block_s_successor_is_the_block_carrying_its_normalized_content() -> None:
    """Delete-and-reinsert of the same content must not shed the block's threads: the
    successor is found by the same normalized equality carry-forward uses."""
    new = apply(
        DeleteBlock(block_id="p2"),
        InsertAfter(section_id="preface", after="p3", markdown="**Two.**"),
        DeleteBlock(block_id="i1"),
        InsertAfter(section_id="heroes", after=None, fields={"id": "HERO-AB-001", "name": "Ash"}),
        DeleteBlock(block_id="p3"),  # gone for good: no block carries "Three."
    )
    assert successors(base(), new, rules=RULES) == {"p2": "n1", "i1": "n2"}


def test_a_changed_reinsert_has_no_successor() -> None:
    new = apply(
        DeleteBlock(block_id="p2"), InsertAfter(section_id="preface", after="p1", markdown="2.")
    )
    assert successors(base(), new, rules=RULES) == {}


def test_a_block_that_already_held_the_content_is_never_a_successor() -> None:
    """Placeholder paragraphs ("TBD.") repeat: a thread on a deleted one must not jump to
    a block that already said the same thing -- it was never deleted and reinserted."""
    preface = base().narrative["preface"]
    old = base().model_copy(update={"narrative": {"preface": (*preface, block("p4", "Two."))}})
    new = apply_changes(old, [DeleteBlock(block_id="p2")], "human:y", declaration=D, mint=minter())
    assert successors(old, new, rules=RULES) == {}
    reinserted = apply_changes(
        old,
        [DeleteBlock(block_id="p2"), InsertAfter(section_id="preface", after="p1", markdown="Two.")],
        "human:y", declaration=D, mint=minter(),
    )  # fmt: skip
    assert successors(old, reinserted, rules=RULES) == {"p2": "n1"}


def test_a_successor_in_another_section_is_not_followed() -> None:
    """Moving a thread across sections would gate it through an unrelated part of the
    document, so only the dropped block's own section is searched."""
    old = base()
    new = old.model_copy(
        update={
            "narrative": {
                "preface": (old.narrative["preface"][0], old.narrative["preface"][2]),
                "coda": (block("n1", "Two."),),
            }
        }
    )
    assert successors(old, new, rules=RULES) == {}


def test_of_several_reinserts_the_first_in_document_order_is_the_successor() -> None:
    new = apply(
        DeleteBlock(block_id="p2"),
        InsertAfter(section_id="preface", after="p3", markdown="Two."),
        InsertAfter(section_id="preface", after="p1", markdown="Two."),
    )
    assert ids(new) == ["p1", "n2", "p3", "n1"]
    assert successors(base(), new, rules=RULES) == {"p2": "n2"}


def test_insert_into_a_declared_section_with_no_header_gives_it_one() -> None:
    # a document drafted under an older declaration has no header for a section that a newer
    # declaration adds; its first insert must not be refused as an unknown section
    assert "deeds" not in base().section_headers
    out = apply(InsertAfter(section_id="deeds", after=None, fields={"name": "Feast"}))
    header = out.section_headers["deeds"]
    assert header not in {"h-doc", "h-pre", "h-her"} and header == "n1"
    assert [i["name"] for i in out.structured["deeds"]] == ["Feast"]
    assert (
        apply(ReplaceBlock(block_id="p2", markdown="Two.")).section_headers
        == base().section_headers
    )
    with pytest.raises(IllegalOp):  # a section no declaration has is still unknown
        apply(InsertAfter(section_id="nope", after=None, markdown="x"))


def test_a_second_insert_goes_into_the_new_section_after_the_first() -> None:
    first = apply(InsertAfter(section_id="deeds", after=None, fields={"name": "Feast"}))
    added = str(first.structured["deeds"][0]["block_id"])
    out = apply_changes(
        first,
        [InsertAfter(section_id="deeds", after=added, fields={"name": "Flood"})],
        "human:y",
        declaration=D,
        mint=minter(),
    )
    assert [i["name"] for i in out.structured["deeds"]] == ["Feast", "Flood"]
    assert out.section_headers["deeds"] == first.section_headers["deeds"]


def test_a_system_section_with_no_header_is_still_not_writable() -> None:
    ballad = StoredContent(
        document_type="ballad",
        prefix="AB",
        document_header="h-doc",
        section_headers={},
        narrative={},
        structured={},
    )
    with pytest.raises(IllegalOp):  # `origin` is populated by the system, never by a change
        apply_changes(
            ballad,
            [InsertAfter(section_id="origin", after=None, fields={"name": "x"})],
            "agent:x",
            declaration=D,
            mint=minter(),
        )
