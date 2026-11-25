"""Labels and ids in the text a change list writes (FR-1.3a amendment, 2026-11-23).

A whole-word `NEW-<n>` label or id-shaped token in the text a first draft or a
suggestion writes is reference data: a declared label becomes its item's id, and a
leftover label or an id that names no item goes back to the agent as `LabelsInvalid`.
Text already saved is never scanned.
"""

import pytest

from meridian.application.docmodel import load_declaration
from meridian.domain.authoring import LabelsInvalid, build_first_draft, to_change_ops

V = load_declaration()


def frd(requirements: list[dict[str, object]], **structured: object) -> dict[str, object]:
    return {
        "narrative": {},
        "structured": {"functional-requirements": requirements, **structured},
        "review_items": [],
    }


def requirement(label: str, statement: str) -> dict[str, object]:
    return {"label": label, "statement": statement}


def criterion(label: str, requirement: str, then: str) -> dict[str, object]:
    shape = {"shape": "behavioural", "given": "a query", "when": "it runs", "then": then}
    return {"label": label, "requirement": requirement, "criterion": shape}


def findings(err: pytest.ExceptionInfo[LabelsInvalid]) -> list[tuple[str, str]]:
    return [(f.code, f.message) for f in err.value.findings]


def test_a_label_in_a_requirement_statement_becomes_its_id() -> None:
    payload = frd(
        [requirement("NEW-2", "Returns matches.")],
        **{"acceptance-criteria": [criterion("NEW-3", "NEW-2", "as NEW-2 states")]},
    )
    stored, _ = build_first_draft(V, "frd", "ACME", payload, "agent:x")
    assert stored.structured["acceptance-criteria"][0]["criterion"]["then"] == (  # type: ignore[index]
        "as REQ-ACME-001 states"
    )


def test_a_longer_label_is_not_split() -> None:
    payload = frd([requirement("NEW-1", "see NEW-12"), requirement("NEW-12", "Ranks.")])
    stored, _ = build_first_draft(V, "frd", "ACME", payload, "agent:x")
    assert stored.structured["functional-requirements"][0]["statement"] == "see REQ-ACME-002"


def test_a_leftover_new_label_is_ref_unresolved() -> None:
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V, "frd", "ACME", frd([requirement("NEW-1", "see NEW-7")]), "agent:x")
    assert [code for code, message in findings(err) if "NEW-7" in message] == ["ref-unresolved"]


def test_an_id_of_no_item_is_ref_unresolved() -> None:
    payload = frd([requirement("NEW-1", "see REQ-ACME-099")])
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V, "frd", "ACME", payload, "agent:x")
    assert [code for code, message in findings(err) if "REQ-ACME-099" in message] == [
        "ref-unresolved"
    ]


BASE, _ = build_first_draft(
    V,
    "frd",
    "ACME",
    frd(
        [requirement("NEW-1", "Returns matches.")],
        **{
            "acceptance-criteria": [
                criterion("NEW-2", "NEW-1", "it answers"),
                criterion("NEW-3", "NEW-1", "it answers fast"),
            ]
        },
    ),
    "agent:x",
)


def insert(statement: str) -> list[dict[str, object]]:
    item = requirement("NEW-9", statement)
    return [{"section": "functional-requirements", "action": "insert", "after": None, "item": item}]


def test_a_dotted_id_matches_whole() -> None:
    assert BASE.structured["acceptance-criteria"][1]["id"] == "AC-ACME-001.2"
    to_change_ops(V, "frd", insert("see AC-ACME-001.2."), BASE)
    with pytest.raises(LabelsInvalid) as err:
        to_change_ops(V, "frd", insert("see AC-ACME-001.7"), BASE)
    assert [code for code, message in findings(err) if "AC-ACME-001.7" in message] == [
        "ref-unresolved"
    ]


def test_a_known_parent_id_passes_and_a_wrong_one_fails() -> None:
    known = frozenset({"GOAL-ACME-001"})
    build_first_draft(
        V, "frd", "ACME", frd([requirement("NEW-1", "for GOAL-ACME-001")]), "agent:x", known=known
    )
    to_change_ops(V, "frd", insert("for GOAL-ACME-001"), BASE, known)
    with pytest.raises(LabelsInvalid) as err:
        to_change_ops(V, "frd", insert("for GOAL-ACME-009"), BASE, known)
    assert [code for code, message in findings(err) if "GOAL-ACME-009" in message] == [
        "ref-unresolved"
    ]


def test_a_label_in_two_sections_used_in_text_is_id_duplicate() -> None:
    feature = {"label": "NEW-1", "name": "n", "summary": "s", "goals": [], "derived_from": []}
    payload = frd([requirement("NEW-1", "see NEW-1")], features=[feature])
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V, "frd", "ACME", payload, "agent:x")
    assert [code for code, message in findings(err) if "NEW-1" in message] == ["id-duplicate"]


def test_a_delete_does_not_scan_old_text() -> None:
    stale = {**BASE.structured["functional-requirements"][0], "statement": "see REQ-ACME-099"}
    base = BASE.model_copy(
        update={"structured": {**BASE.structured, "functional-requirements": (stale,)}}
    )
    other = str(base.structured["acceptance-criteria"][1]["block_id"])
    delete = {"section": "acceptance-criteria", "action": "delete", "block_id": other}
    to_change_ops(V, "frd", [delete], base)


def test_narrative_markdown_is_rewritten_and_scanned() -> None:
    goal = {"label": "NEW-1", "outcome": "Answers come fast", "success_metric": "p95 under 1 s"}
    payload = {
        "narrative": {"business-problem": ["NEW-1 covers it"]},
        "structured": {"goals": [goal]},
        "review_items": [],
    }
    stored, _ = build_first_draft(V, "prd", "ACME", payload, "agent:x")
    block = stored.narrative["business-problem"][0]
    assert (block.markdown, block.text) == ("GOAL-ACME-001 covers it", "GOAL-ACME-001 covers it")
    with pytest.raises(LabelsInvalid):
        build_first_draft(
            V, "prd", "ACME", {**payload, "narrative": {"business-problem": ["NEW-4"]}}, "agent:x"
        )


def test_a_replaced_item_text_is_rewritten_and_scanned() -> None:
    saved = BASE.structured["functional-requirements"][0]
    assert saved["id"] == "REQ-ACME-001"

    def replace(statement: str) -> list[dict[str, object]]:
        change = {
            "section": "functional-requirements",
            "action": "replace",
            "block_id": saved["block_id"],
            "item": requirement("NEW-4", statement),
        }
        return [change, *insert("Ranks.")]

    # The insert is numbered after REQ-ACME-001, so NEW-9 becomes REQ-ACME-002.
    ops = to_change_ops(V, "frd", replace("see NEW-9"), BASE)
    assert "see REQ-ACME-002" in [op.fields["statement"] for op in ops if op.fields]  # type: ignore[union-attr]
    with pytest.raises(LabelsInvalid) as err:
        to_change_ops(V, "frd", replace("see REQ-ACME-099"), BASE)
    (found,) = err.value.findings
    assert found.item == "REQ-ACME-001"
    assert "REQ-ACME-099" in found.message
    assert "REQ-{prefix}-NNN" in found.message


def test_a_review_item_note_is_rewritten_and_scanned() -> None:
    note = {"kind": "question", "rating": "advisory", "section": "functional-requirements"}
    payload = frd([requirement("NEW-1", "Returns."), requirement("NEW-2", "Ranks.")])
    payload["review_items"] = [{**note, "note": "NEW-2 ships with NEW-1"}]
    _, (item,) = build_first_draft(V, "frd", "ACME", payload, "agent:x")
    assert item.note == "REQ-ACME-002 ships with REQ-ACME-001"
    payload["review_items"] = [{**note, "note": "see NEW-9"}]
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V, "frd", "ACME", payload, "agent:x")
    assert [(f.code, f.field) for f in err.value.findings] == [
        ("ref-unresolved", "review item note")
    ]
