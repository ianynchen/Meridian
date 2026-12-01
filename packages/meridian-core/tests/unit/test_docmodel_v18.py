"""Version 18 of the declaration (MERIDIAN-115, MERIDIAN-118; owner decisions 2026-12-01):
a module and a data entity of a low-level TDD have ids, a scenario says which other
components it needs, and a work order names what it builds by id and the decisions that it
follows; `area` is gone."""

from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel import Field

D = load_declaration(18)
LOW = D.document_type("low-level-tdd")
PLAN = D.document_type("plan")


def _fields(fields: tuple[Field, ...]) -> dict[str, Field]:
    return {f.name: f for f in fields}


def _without_new_parts(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    low = next(t for t in d["document_types"] if t["id"] == "low-level-tdd")
    for section in low["sections"]:
        if section["id"] in ("internal-structure", "data-model"):
            section["item"]["id_pattern"] = None
            section["guidance"] = ""
        if section["id"] == "integration-scenarios":
            section["guidance"] = ""
            section["item"]["fields"] = [
                f for f in section["item"]["fields"] if f["name"] != "needs"
            ]
            for field in section["item"]["fields"]:
                field["covers_except"] = None
        if section["id"] == "design-summary":
            section["guidance"] = ""
            section["item"]["fields"] = [
                f for f in section["item"]["fields"] if f["name"] != "proven_elsewhere"
            ]
    low["review_criteria"] = [c for c in low["review_criteria"] if c["id"] != "alone"]
    plan = next(t for t in d["document_types"] if t["id"] == "plan")
    orders = next(s for s in plan["sections"] if s["id"] == "work-orders")
    orders["guidance"] = ""
    orders["item"]["fields"] = [
        f for f in orders["item"]["fields"] if f["name"] not in ("builds", "follows", "area")
    ]
    for criterion in plan["review_criteria"]:
        if criterion["id"] in ("whole", "order"):
            criterion["question"] = ""
    return d


def test_v18_is_version_18() -> None:
    assert D.version == 18


def test_v18_differs_from_v17_only_by_the_ids_the_needs_and_the_work_order_fields() -> None:
    assert _without_new_parts(load_declaration(17)) == _without_new_parts(D)


def test_a_module_and_a_data_entity_have_ids() -> None:
    assert LOW.section("internal-structure").item.id_pattern == "MOD-{prefix}-NN"  # type: ignore[union-attr]
    assert LOW.section("data-model").item.id_pattern == "ENT-{prefix}-NN"  # type: ignore[union-attr]


def test_a_scenario_names_the_other_components_that_it_needs() -> None:
    item = LOW.section("integration-scenarios").item
    assert item is not None
    needs = _fields(item.fields)["needs"]
    assert (needs.type, needs.to, needs.many, needs.required) == (
        "ref", "tdd.components", True, False,
    )  # fmt: skip
    assert "alone" in [c.id for c in LOW.review_criteria]


def test_a_work_order_names_what_it_builds_and_what_it_follows() -> None:
    item = PLAN.section("work-orders").item
    assert item is not None
    fields = _fields(item.fields)
    assert list(fields) == ["title", "goal", "builds", "follows", "proof", "no_proof", "depends_on"]
    assert fields["builds"].to == (
        "low-level-tdd.internal-structure", "low-level-tdd.data-model", "low-level-tdd.flows",
        "low-level-tdd.contract-details", "low-level-tdd.architecture-delta",
    )  # fmt: skip
    assert fields["builds"].covers  # each module and each entity is in a work order
    assert (fields["follows"].to, fields["follows"].required, fields["follows"].covers) == (
        "low-level-tdd.design-decisions", False, False,
    )  # fmt: skip


def test_a_design_can_say_that_a_criterion_is_proven_elsewhere() -> None:
    # One requirement, two criteria: the first has a scenario, the second cannot have one.
    from meridian.application.docmodel import check_against_parent
    from meridian.domain.authoring import StoredContent
    from meridian.domain.docmodel import DocumentContent

    meta = {"block_id": "b", "authored_by": "agent:x"}
    frd = StoredContent(
        document_type="frd", prefix="LIB", document_header="h", section_headers={}, narrative={},
        structured={
            "functional-requirements": ({**meta, "id": "REQ-LIB-01"},),
            "acceptance-criteria": (
                {**meta, "id": "AC-LIB-01.1", "requirement": "REQ-LIB-01"},
                {**meta, "id": "AC-LIB-01.2", "requirement": "REQ-LIB-01"},
            ),
        },
    )  # fmt: skip

    def uncovered(summary: dict[str, object]) -> list[str]:
        low = DocumentContent(
            document_type="low-level-tdd", prefix="LIB1", narrative={},
            structured={
                "design-summary": ({"summary": "s", "realizes": ["REQ-LIB-01"], **summary},),
                "integration-scenarios": (
                    {"id": "IS-LIB1-01", "requirements": ["REQ-LIB-01", "AC-LIB-01.1"]},
                ),
            },
        )  # fmt: skip
        found = check_against_parent(D, low, {"frd": frd})
        return [f.message for f in found if f.code == "ref-uncovered"]

    assert uncovered({}) == ["no integration-scenarios.requirements names AC-LIB-01.2"]
    entry = {"entry": "e1", "criterion": "AC-LIB-01.2", "reason": "The loan service decides it."}
    assert uncovered({"proven_elsewhere": [entry]}) == []
    # an entry for another criterion does not help, and a reason is required
    other = entry | {"criterion": "AC-LIB-01.1"}
    assert uncovered({"proven_elsewhere": [other]}) != []
    summary = LOW.section("design-summary").item
    assert summary is not None
    records = _fields(summary.fields)["proven_elsewhere"]
    assert _fields(records.fields)["reason"].required


def test_covers_except_needs_covers_from() -> None:
    import pytest

    from meridian.domain.docmodel import Field as F

    with pytest.raises(ValueError, match="'covers_except' needs 'covers_from'"):
        F(name="x", type="ref", required=False, to="frd.acceptance-criteria", covers_except="a.b")


def test_a_wrong_covers_except_path_fails_when_the_declaration_loads() -> None:
    from importlib import resources

    import pytest

    from meridian.application.docmodel import DeclarationError, parse_declaration

    text = (resources.files("meridian.domain.docmodel") / "v18.yaml").read_text()
    good = "covers_except: design-summary.proven_elsewhere.criterion"
    assert good in text
    for wrong in (
        "design-summary.proven_elsewhere.reason",
        "design-summary.nothing",
        "design-summary",
    ):
        with pytest.raises(DeclarationError, match="names no ref field of 'low-level-tdd'"):
            parse_declaration(text.replace(good, f"covers_except: {wrong}"))
