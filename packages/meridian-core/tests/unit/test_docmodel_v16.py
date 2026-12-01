"""Version 16 of the declaration: the low-level TDD's Flows section and the Error Handling
`outside_flows` field (low-level-flows §3.1), and the builder rule in two texts (MERIDIAN-107)."""

from meridian.application.docmodel import (
    check_document,
    format_instructions,
    load_declaration,
    output_schema,
)
from meridian.application.docmodel.template import empty_content
from meridian.domain.docmodel import Field

D = load_declaration(16)
SECTION = "flows"


def _without_new_parts(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    low = next(t for t in d["document_types"] if t["id"] == "low-level-tdd")
    low["sections"] = [s for s in low["sections"] if s["id"] != SECTION]
    errors = next(s for s in low["sections"] if s["id"] == "error-handling")
    errors["item"]["fields"] = [f for f in errors["item"]["fields"] if f["name"] != "outside_flows"]
    # The builder-owns-its-operations rule (MERIDIAN-107): two texts, no structure.
    next(s for s in low["sections"] if s["id"] == "contract-details")["guidance"] = ""
    next(c for c in low["review_criteria"] if c["id"] == "fits")["question"] = ""
    return d


def test_v16_is_version_16() -> None:
    assert D.version == 16


def test_v16_differs_from_v15_only_by_flows_outside_flows_and_the_builder_texts() -> None:
    assert _without_new_parts(load_declaration(15)) == _without_new_parts(D)


def _fields(fields: tuple[Field, ...]) -> dict[str, Field]:
    return {f.name: f for f in fields}


def test_flows_follows_error_handling_and_is_required() -> None:
    low = D.document_type("low-level-tdd")
    ids = [s.id for s in low.sections]
    assert ids[ids.index("error-handling") + 1] == SECTION
    flows = low.section(SECTION)
    assert flows.required and flows.holds == "list" and flows.part == "structured"
    assert flows.item is not None and flows.item.id_pattern == "LF-{prefix}-NN"


def test_the_flow_fields() -> None:
    item = D.document_type("low-level-tdd").section(SECTION).item
    assert item is not None
    fields = _fields(item.fields)
    assert list(fields) == ["name", "refines", "implements", "inputs", "steps", "endings"]
    assert (fields["refines"].to, fields["refines"].required) == ("tdd.key-flows", False)
    assert (fields["implements"].to, fields["implements"].many) == (
        "tdd.contracts.operations",
        False,
    )
    assert fields["inputs"].many and fields["inputs"].required
    steps, endings = fields["steps"], fields["endings"]
    assert (steps.type, steps.key, steps.required) == ("records", "step", True)
    subs = _fields(steps.fields)
    assert list(subs) == ["step", "actor", "action", "calls", "uses", "reads", "gives", "takes"]
    assert (subs["calls"].type, subs["calls"].to) == ("ref", "tdd.contracts.operations")
    assert all(subs[n].many and not subs[n].required for n in ("uses", "reads", "gives", "takes"))
    assert (endings.type, endings.key, endings.required) == ("records", "name", True)
    ends = _fields(endings.fields)
    assert list(ends) == ["name", "kind", "after", "handles", "writes", "releases", "keeps",
                          "returns"]  # fmt: skip
    assert ends["kind"].values == ("success", "error", "cancel", "time-out")
    assert (ends["handles"].type, ends["handles"].to) == ("ref", "error-handling")
    assert ends["releases"].many and not ends["keeps"].required
    assert all(ends[n].required for n in ("name", "kind", "after", "writes", "returns"))


def test_error_handling_takes_outside_flows() -> None:
    item = D.document_type("low-level-tdd").section("error-handling").item
    assert item is not None
    outside = _fields(item.fields)["outside_flows"]
    assert (outside.type, outside.required) == ("text", False)


def test_a_new_low_level_tdd_lacks_flows_at_the_gate_only() -> None:
    codes = [
        (f.code, f.section) for f in check_document(D, empty_content(D, "low-level-tdd", "LIB3"))
    ]
    assert ("section-missing", SECTION) in codes


def test_the_instructions_and_schema_carry_flows() -> None:
    assert "Flows" in format_instructions(D, "low-level-tdd")
    assert SECTION in str(output_schema(D, "low-level-tdd"))
