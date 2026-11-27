"""Cites that code requires (design-review-loop §6): a field about today's system that holds
no `[evidence: …]` marker is the finding `evidence-required`, one test per row of the table."""

from docmodel_fixtures import _stored

from meridian.application.authoring.service import OWNER_GATE_CODES
from meridian.application.docmodel import check_against_parent, check_document, load_declaration
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()
CITE = "[evidence: github.com/lib/desk@abc1234:src/loans.py#L3-L9]"
COMPONENT = {"id": "COMP-LIB-01", "name": "desk", "op": "add", "responsibility": "Lends."}
SHELF = {"entity": "#shelf-index", "kind": "component", "description": "Finds a book.",
         "as_of": "2026-11-01", "evidence": ["github.com/lib/desk@abc1234:src/shelf.py#L1-L4"]}  # fmt: skip


def contract(**extra: object) -> dict[str, object]:
    op = {"name": "lend", "input": "A book id.", "output": "A loan.", "errors": "none",
          "outside_flows": "A test fixture."}  # fmt: skip
    return {"id": "CON-LIB-01", "name": "loans", "kind": "api", "op": "add",
            "parties": ["COMP-LIB-01"], "description": "Lends a book.", "operations": [op],
            **extra}  # fmt: skip


def delta(**extra: object) -> dict[str, object]:
    return {"id": "DELTA-LIB-001", "op": "add", "kind": "component", "subject": "desk",
            "driven_by": ["REQ-LIB-001"], "verification": "review-only", **extra}  # fmt: skip


def tdd(**structured: object) -> DocumentContent:
    return DocumentContent(
        document_type="tdd",
        prefix="LIB",
        narrative={},
        structured={
            "components": (COMPONENT,),
            **{k.replace("_", "-"): v for k, v in structured.items()},
        },  # type: ignore[dict-item]
    )


def required(content: DocumentContent) -> list[tuple[str | None, str | None, str | None]]:
    return [
        (f.section, f.item, f.field)
        for f in check_document(D, content)
        if f.code == "evidence-required"
    ]


def test_evidence_required_refuses_a_save_and_the_gate_reads_it_for_the_owner() -> None:
    assert "evidence-required" not in COMPLETENESS_CODES
    assert "evidence-required" in OWNER_GATE_CODES


# -- Current Architecture (TDD): evidence, always -----------------------------------------------


def test_a_current_architecture_entry_with_no_evidence_needs_a_cite() -> None:
    bare = {k: v for k, v in SHELF.items() if k != "evidence"}
    found = [
        f
        for f in check_document(D, tdd(current_architecture=(bare,)))
        if f.code == "evidence-required"
    ]
    assert found == [
        DocFinding(
            code="evidence-required",
            section="current-architecture",
            item="#1",
            field="evidence",
            message=("#1 evidence states a fact about today: cite it with [evidence: …]"),
        )
    ]


def test_the_current_architecture_evidence_field_is_required() -> None:
    item = D.document_type("tdd").section("current-architecture").item
    assert item is not None
    evidence = next(f for f in item.fields if f.name == "evidence")
    # not `required`: an owner entry with no cite is saved, and the gate names it
    assert (evidence.required, evidence.evidence, evidence.evidence_when) == (False, "required", ())


def test_a_current_architecture_entry_with_a_cite_needs_no_other() -> None:
    assert required(tdd(current_architecture=(SHELF,))) == []


# -- Architecture Delta (both levels): from, when op is change or remove -------------------------


def test_a_delta_that_changes_or_removes_needs_a_cite_in_from() -> None:
    for op in ("change", "remove"):
        content = tdd(architecture_delta=(delta(op=op, **{"from": "One desk."}),))
        assert required(content) == [("architecture-delta", "DELTA-LIB-001", "from")]
        # no `from` at all: the state before is not stated, so it is not cited
        assert required(tdd(architecture_delta=(delta(op=op),))) == [
            ("architecture-delta", "DELTA-LIB-001", "from")
        ]
        cited = tdd(architecture_delta=(delta(op=op, **{"from": f"One desk. {CITE}"}),))
        assert required(cited) == []


def test_a_delta_that_adds_needs_no_cite() -> None:
    assert required(tdd(architecture_delta=(delta(),))) == []


def test_a_low_level_delta_that_changes_needs_a_cite_in_from() -> None:
    entry = {**delta(op="change", **{"from": "One desk."}), "id": "DELTA-LIB3-001"}
    low = DocumentContent(
        document_type="low-level-tdd", prefix="LIB3", narrative={},
        structured={"architecture-delta": (entry,)},
    )  # fmt: skip
    assert required(low) == [("architecture-delta", "DELTA-LIB3-001", "from")]


# -- Contracts (TDD): description, R4 ------------------------------------------------------------


def test_a_contract_that_changes_needs_a_cite() -> None:
    assert required(tdd(contracts=(contract(op="change"),))) == [
        ("contracts", "CON-LIB-01", "description")
    ]
    cited = contract(op="change", description=f"Lends a book. {CITE}")
    assert required(tdd(contracts=(cited,))) == []


def test_a_contract_with_a_current_architecture_party_needs_a_cite() -> None:
    content = tdd(contracts=(contract(others=["#shelf-index"]),), current_architecture=(SHELF,))
    assert required(content) == [("contracts", "CON-LIB-01", "description")]


def test_a_contract_whose_operation_names_a_current_architecture_entity_needs_a_cite() -> None:
    named = contract()
    named["operations"] = [{**named["operations"][0], "input": "A book id from #shelf-index."}]  # type: ignore[index]
    content = tdd(contracts=(named,), current_architecture=(SHELF,))
    assert required(content) == [("contracts", "CON-LIB-01", "description")]


def test_a_mention_of_an_entity_not_in_current_architecture_needs_no_cite() -> None:
    content = tdd(contracts=(contract(description="Lends a book to #new-kiosk."),),
                  current_architecture=(SHELF,))  # fmt: skip
    assert required(content) == []


def test_a_new_contract_with_no_others_and_no_mention_needs_no_cite() -> None:
    assert required(tdd(contracts=(contract(),), current_architecture=(SHELF,))) == []


# -- Contracts (detail) (low level): detail, when its TDD contract needs a cite -------------------


def _detail(text: str) -> DocumentContent:
    item = {"id": "CD-LIB3-01", "contract": "CON-LIB-01", "operations": ["CON-LIB-01.lend"],
            "detail": text}  # fmt: skip
    return DocumentContent(
        document_type="low-level-tdd", prefix="LIB3", narrative={},
        structured={"contract-details": (item,)},
    )  # fmt: skip


def _parent(con: dict[str, object]) -> dict[str, object]:
    return {"tdd": _stored("tdd", "LIB", {"components": [COMPONENT], "contracts": [con],
                                          "current-architecture": [{**SHELF, "id": "ca-1"}]})}  # fmt: skip


def _against(content: DocumentContent, con: dict[str, object]) -> list[DocFinding]:
    return [
        f
        for f in check_against_parent(D, content, _parent(con))  # type: ignore[arg-type]
        if f.code == "evidence-required"
    ]


def test_a_contract_detail_needs_a_cite_when_its_tdd_contract_does() -> None:
    found = _against(_detail("Fields."), contract(op="change"))
    message = "CD-LIB3-01 detail states a fact about today: cite it with [evidence: …]"
    assert [(f.section, f.item, f.field, f.message) for f in found] == [
        ("contract-details", "CD-LIB3-01", "detail", message)
    ]
    assert _against(_detail(f"Fields. {CITE}"), contract(op="change")) == []
    # the parent's rule holds also when the TDD contract itself has its cite
    assert len(_against(_detail("Fields."), contract(op="change", description=CITE))) == 1


def test_a_contract_detail_of_a_new_contract_needs_no_cite() -> None:
    assert _against(_detail("Fields."), contract()) == []
    # the document alone, with no parent, raises nothing
    assert required(_detail("Fields.")) == []


def test_the_checks_list_names_each_required_cite() -> None:
    from meridian.application.docmodel import describe_checks

    assert "current-architecture: evidence holds a cite" in describe_checks(D, "tdd")
    assert (
        "contracts: description holds an [evidence: …] cite when op is change, or others is not"
        " empty, or a text names a #mention of a current-architecture entity"
    ) in describe_checks(D, "tdd")
    assert (
        "contract-details: detail holds an [evidence: …] cite when the item that contract names"
        " needs one"
    ) in describe_checks(D, "low-level-tdd")
