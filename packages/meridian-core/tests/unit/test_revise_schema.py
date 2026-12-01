"""The revise output: suggestions of changes, and their mapping to change ops (journey §2).

A revise run names existing blocks by block id and gives new items a label;
`to_change_ops` turns one suggestion's changes into ops over the base, gives each
inserted item the next id of its pattern and rewrites the labels the suggestion
refers to.
"""

from collections.abc import Callable
from itertools import count

import pytest

from meridian.application.docmodel import check_document, load_declaration, revise_schema
from meridian.domain.authoring import (
    DeleteBlock,
    IllegalOp,
    InsertAfter,
    LabelsInvalid,
    ReplaceBlock,
    UnknownBlock,
    apply_changes,
    build_first_draft,
    is_out_of_date,
    read_hashes,
    to_change_ops,
)

V = load_declaration(5)

DRAFT: dict[str, object] = {
    "narrative": {
        "business-problem": ["Search is slow."],
        "product-description": ["A faster search."],
    },
    "structured": {
        "personas": [{"name": "Reader", "description": "Looks things up."}],
        "goals": [
            {"label": "G1", "outcome": "Answers come fast", "success_metric": "p95 under 1 s"},
            {"label": "G2", "outcome": "Answers are right", "success_metric": "95% precision"},
        ],
    },
    "review_items": [],
}


def minter() -> Callable[[], str]:
    numbers = count(1)
    return lambda: f"n{next(numbers)}"


BASE, _ = build_first_draft(V, "prd", "SRCH", DRAFT, "agent:x", mint=minter())
PROBLEM = BASE.narrative["business-problem"][0].block_id
GOAL_1, GOAL_2 = (str(g["block_id"]) for g in BASE.structured["goals"])


def goal(label: str, outcome: str) -> dict[str, object]:
    return {"label": label, "outcome": outcome, "success_metric": "yes or no"}


def change(section: str, action: str, **rest: object) -> dict[str, object]:
    return {"section": section, "action": action, "block_id": None, "after": None, **rest}


SUGGESTION = [
    change("business-problem", "replace", block_id=PROBLEM, markdown="Search takes 9 s."),
    change("goals", "insert", item=goal("G3", "Answers stay fresh")),
    change(
        "grouping-sequencing",
        "insert",
        item={"goal": "G3", "relation": "requires", "related_goals": ["GOAL-SRCH-001"], "why": "x"},
    ),
]


def test_the_revise_schema_accepts_a_suggestion() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    output = {
        "suggestions": [{"reason": "Sharper problem", "changes": SUGGESTION}],
        "review_items": [],
    }
    jsonschema.Draft202012Validator(revise_schema(V, "prd")).validate(output)


def test_the_revise_schema_requires_every_property() -> None:  # R4: strict-mode invariant
    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "properties" in node:
                assert sorted(node["required"]) == sorted(node["properties"]), node
                assert node["additionalProperties"] is False
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for type_id in ("prd", "frd"):
        walk(revise_schema(V, type_id))


def test_changes_become_ops_with_new_ids_and_resolved_labels() -> None:
    ops = to_change_ops(V, "prd", SUGGESTION, BASE)
    assert ops[0] == ReplaceBlock(block_id=PROBLEM, markdown="Search takes 9 s.")
    assert ops[1] == InsertAfter(
        section_id="goals",
        after=GOAL_2,  # no anchor: the end of the section
        fields={
            "id": "GOAL-SRCH-003",
            "outcome": "Answers stay fresh",
            "success_metric": "yes or no",
        },
    )
    assert ops[2] == InsertAfter(
        section_id="grouping-sequencing",
        fields={"goal": "GOAL-SRCH-003", "relation": "requires",
                "related_goals": ["GOAL-SRCH-001"], "why": "x"},
    )  # fmt: skip
    revised = apply_changes(BASE, ops, "agent:x", declaration=V, mint=minter())
    assert check_document(V, revised.as_document_content()) == []


def test_new_ids_continue_from_the_highest_in_the_base() -> None:
    gone = apply_changes(BASE, [DeleteBlock(block_id=GOAL_1)], "agent:x", declaration=V)
    ops = to_change_ops(V, "prd", [change("goals", "insert", item=goal("G9", "More"))], gone)
    assert isinstance(ops[0], InsertAfter)
    assert ops[0].fields is not None
    assert ops[0].fields["id"] == "GOAL-SRCH-003"


def test_an_id_that_an_earlier_revision_had_is_not_given_again() -> None:
    # GOAL-SRCH-002, the highest id, is deleted: the base alone would give 002 again.
    gone = apply_changes(BASE, [DeleteBlock(block_id=GOAL_2)], "agent:x", declaration=V)
    new = [change("goals", "insert", item=goal("G9", "More"))]
    again = to_change_ops(V, "prd", new, gone)
    assert isinstance(again[0], InsertAfter) and again[0].fields is not None
    assert again[0].fields["id"] == "GOAL-SRCH-002"  # with no history: the old behaviour
    used = {"GOAL-SRCH-001", "GOAL-SRCH-002", "NFR-SRCH-009", "not an id"}
    ops = to_change_ops(V, "prd", new, gone, used=used)
    assert isinstance(ops[0], InsertAfter) and ops[0].fields is not None
    assert ops[0].fields["id"] == "GOAL-SRCH-003"  # the gap stays; another pattern's id is not read


def test_a_dotted_id_counts_its_minor_under_its_major_from_the_history() -> None:
    from meridian.domain.authoring.changes import _highest

    frd = load_declaration().document_type("frd")
    empty = BASE.model_copy(update={"document_type": "frd", "prefix": "ACME", "structured": {}})
    # AC-ACME-001.3 was deleted; an id of another prefix and an undotted NFR move no counter.
    used = {"AC-ACME-001.3", "AC-ACME-001.12", "AC-ACME-002.1", "AC-ACME1-001.40", "NFR-ACME-005"}
    highest = _highest(frd, empty, used)
    pattern = frd.section("acceptance-criteria").item.id_pattern  # type: ignore[union-attr]
    assert (highest[(pattern, 1)], highest[(pattern, 2)]) == (12, 1)
    assert not any(value in (40, 5) for value in highest.values())


def test_an_item_saved_before_its_section_had_ids_gets_one_and_keeps_it() -> None:
    from meridian.domain.authoring import with_item_ids

    latest = load_declaration()
    old = BASE.model_copy(
        update={
            "document_type": "low-level-tdd",
            "prefix": "LIB3",
            "structured": {
                "internal-structure": (
                    {"block_id": "b1", "authored_by": "agent:x", "module": "Loans"},
                    {
                        "block_id": "b2",
                        "authored_by": "agent:x",
                        "id": "MOD-LIB3-04",
                        "module": "Jobs",
                    },
                    {"block_id": "b3", "authored_by": "agent:x", "module": "Mail"},
                ),
                "flows": ({"block_id": "b4", "authored_by": "agent:x", "id": "LF-LIB3-01"},),
            },
        }
    )
    once = with_item_ids(latest, old)
    assert [i["id"] for i in once.structured["internal-structure"]] == [
        "MOD-LIB3-05", "MOD-LIB3-04", "MOD-LIB3-06",
    ]  # fmt: skip
    assert once.structured["flows"] == old.structured["flows"]
    assert with_item_ids(latest, once) == once and with_item_ids(latest, old) == once


def test_two_inserts_at_the_end_keep_their_order() -> None:
    changes = [change("goals", "insert", item=goal(f"N{n}", f"Goal {n}")) for n in (1, 2)]
    revised = apply_changes(
        BASE, to_change_ops(V, "prd", changes, BASE), "agent:x", declaration=V, mint=minter()
    )
    assert [g["id"] for g in revised.structured["goals"]] == [
        "GOAL-SRCH-001", "GOAL-SRCH-002", "GOAL-SRCH-003", "GOAL-SRCH-004",
    ]  # fmt: skip


def test_an_insert_at_the_end_skips_a_block_the_suggestion_deletes() -> None:
    changes = [
        change("goals", "delete", block_id=GOAL_2, item=None),
        change("goals", "insert", item=goal("G9", "New")),
    ]
    ops = to_change_ops(V, "prd", changes, BASE)
    assert isinstance(ops[1], InsertAfter)
    assert ops[1].after == GOAL_1
    revised = apply_changes(BASE, ops, "agent:x", declaration=V, mint=minter())
    assert [g["id"] for g in revised.structured["goals"]] == ["GOAL-SRCH-001", "GOAL-SRCH-003"]


def test_an_insert_labelled_with_a_saved_id_is_id_duplicate() -> None:
    changes = [
        change("goals", "insert", item=goal("GOAL-SRCH-001", "New")),
        change(
            "grouping-sequencing",
            "insert",
            item={
                "goal": "GOAL-SRCH-002",
                "relation": "requires",
                "related_goals": ["GOAL-SRCH-001"],
                "why": "x",
            },
        ),
    ]
    with pytest.raises(LabelsInvalid) as err:
        to_change_ops(V, "prd", changes, BASE)
    assert [(f.code, f.section) for f in err.value.findings] == [("id-duplicate", "goals")]


def test_two_replaces_with_one_label_are_id_duplicate() -> None:
    changes = [
        change("goals", "replace", block_id=GOAL_1, item=goal("G1", "a")),
        change("goals", "replace", block_id=GOAL_2, item=goal("G1", "b")),
    ]
    with pytest.raises(LabelsInvalid) as err:
        to_change_ops(V, "prd", changes, BASE)
    assert [(f.code, f.item) for f in err.value.findings] == [("id-duplicate", "GOAL-SRCH-002")]


def test_a_replaced_item_keeps_its_id_and_its_label_resolves_to_it() -> None:
    changes = [
        change("goals", "replace", block_id=GOAL_1, item=goal("G1", "Answers come faster")),
        change(
            "grouping-sequencing",
            "insert",
            item={
                "goal": "G1",
                "relation": "ships-with",
                "related_goals": ["GOAL-SRCH-002"],
                "why": "x",
            },
        ),
    ]
    ops = to_change_ops(V, "prd", changes, BASE)
    assert ops[0] == ReplaceBlock(
        block_id=GOAL_1, fields={"outcome": "Answers come faster", "success_metric": "yes or no"}
    )
    assert isinstance(ops[1], InsertAfter)
    assert ops[1].fields is not None
    assert ops[1].fields["goal"] == "GOAL-SRCH-001"
    revised = apply_changes(BASE, ops, "agent:x", declaration=V, mint=minter())
    assert revised.structured["goals"][0]["id"] == "GOAL-SRCH-001"


def test_a_delete_carries_no_payload() -> None:
    deletes = [
        change("goals", "delete", block_id=GOAL_2, item=None),
        change("business-problem", "delete", block_id=PROBLEM, markdown=None),
    ]
    output = {"suggestions": [{"reason": "Less", "changes": deletes}], "review_items": []}
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator(revise_schema(V, "prd")).validate(output)
    ops = to_change_ops(V, "prd", deletes, BASE)
    assert ops == (DeleteBlock(block_id=GOAL_2), DeleteBlock(block_id=PROBLEM))


@pytest.mark.parametrize(
    "bad",
    [
        change("goals", "replace", block_id=GOAL_1, item=None),
        change("goals", "insert", item=None),
        change("business-problem", "replace", block_id=PROBLEM, markdown=None),
        change("business-problem", "insert", markdown=None),
    ],
)
def test_a_replace_or_insert_without_a_payload_is_refused(bad: dict[str, object]) -> None:
    with pytest.raises(IllegalOp):
        to_change_ops(V, "prd", [bad], BASE)


@pytest.mark.parametrize(
    "bad",
    [
        change("goals", "replace", block_id="nope", item=goal("G1", "x")),
        change("business-problem", "delete", block_id="nope", markdown=""),
        change("goals", "insert", after="nope", item=goal("G3", "x")),
    ],
)
def test_an_unknown_block_id_raises(bad: dict[str, object]) -> None:
    with pytest.raises(UnknownBlock):
        to_change_ops(V, "prd", [bad], BASE)


def test_a_criterion_counts_on_under_its_requirement() -> None:
    frd, _ = build_first_draft(V, "frd", "SRCH", {
        "narrative": {"feature-summary": ["Query the index."]},
        "structured": {
            "functional-requirements": [{"label": "R1", "statement": "Returns matches."}],
            "acceptance-criteria": [{"label": "C1", "requirement": "R1",
                                     "criterion": {"shape": "invariant", "always": "a match"}}],
        },
        "review_items": [],
    }, "agent:x")  # fmt: skip
    criterion = {"shape": "invariant", "always": "sorted"}
    changes = [
        change("acceptance-criteria", "insert",
               item={"label": "C2", "requirement": "REQ-SRCH-001", "criterion": criterion}),
        change("functional-requirements", "insert", item={"label": "R2", "statement": "Pages."}),
        change("acceptance-criteria", "insert",
               item={"label": "C3", "requirement": "R2", "criterion": criterion}),
    ]  # fmt: skip
    ops = to_change_ops(V, "frd", changes, frd)
    ids = [op.fields["id"] for op in ops if isinstance(op, InsertAfter) and op.fields]
    assert sorted(ids) == ["AC-SRCH-001.2", "AC-SRCH-002.1", "REQ-SRCH-002"]


def test_read_hashes_cover_an_insert_anchor_and_a_delete_target() -> None:
    changes = [
        change("goals", "insert", after=GOAL_1, item=goal("G3", "Answers stay fresh")),
        change("goals", "delete", block_id=GOAL_2),
        change("goals", "insert", item=goal("G4", "Unanchored")),
    ]
    read = read_hashes(BASE, changes)
    assert set(read) == {GOAL_1, GOAL_2}
    assert not is_out_of_date(read, BASE)
    edited = apply_changes(
        BASE, [ReplaceBlock(block_id=GOAL_1, fields={"outcome": "x", "success_metric": "y"})],
        "human:x", declaration=V,
    )  # fmt: skip
    assert is_out_of_date(read, edited)
    gone = apply_changes(BASE, [DeleteBlock(block_id=GOAL_2)], "human:x", declaration=V)
    assert is_out_of_date(read, gone)
    other = apply_changes(
        BASE, [ReplaceBlock(block_id=PROBLEM, markdown="Other.")], "human:x", declaration=V
    )
    assert not is_out_of_date(read, other)


def test_a_second_nfr_under_the_same_tightens_counts_on() -> None:
    v6 = load_declaration()
    nfr = {"statement": "s", "target": "t", "feature": "F1", "tightens": "NFR-SRCH-002"}
    frd, _ = build_first_draft(v6, "frd", "SRCH", {
        "narrative": {},
        "structured": {
            "features": [{"label": "F1", "name": "n", "summary": "s", "goals": [],
                          "derived_from": []}],
            "feature-nfrs": [{"label": "N1", **nfr}],
        },
        "review_items": [],
    }, "agent:x")  # fmt: skip
    ops = to_change_ops(
        v6,
        "frd",
        [change("feature-nfrs", "insert", item={"label": "N2", **nfr, "feature": "FEAT-SRCH-01"})],
        frd,
    )
    ids = [op.fields["id"] for op in ops if isinstance(op, InsertAfter) and op.fields]
    assert ids == ["NFR-SRCH-002.2"]


def test_schema_has_coherence_only_when_asked() -> None:
    """The self-check (design-review-loop §3): `coherence` is in the output of a writing run
    that checks its groups, one `{group, result, note}` for each group."""
    v = load_declaration()
    assert "coherence" not in revise_schema(v, "tdd")["properties"]  # type: ignore[operator]
    schema = revise_schema(v, "tdd", coherence=True)
    entry = schema["properties"]["coherence"]["items"]  # type: ignore[index]
    assert entry["properties"] == {
        "group": {"type": "string"},
        "result": {"enum": ["ok", "conflict"]},
        "note": {"type": "string"},
    }
    assert entry["required"] == ["group", "result", "note"]
    assert "coherence" in revise_schema(v, "tdd", rounds=True, coherence=True)["properties"]  # type: ignore[operator]
