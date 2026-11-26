"""Version 9 of the declaration: ancestor refs, list refs and the `settle` rule."""

import pytest
from pydantic import ValidationError

from meridian.application.docmodel import (
    DeclarationError,
    format_instructions,
    load_declaration,
    parse_declaration,
)
from meridian.domain.docmodel.model import Field, Section

D = load_declaration(9)

SETTLE = {"field": "state", "open": "open", "settled": "decided", "needs": ["choice"]}


def _section(settle: dict[str, object], part: str = "structured") -> Section:
    fields = [
        {"name": "state", "type": "tag", "values": ["open", "decided"], "required": True},
        {"name": "many", "type": "tag", "values": ["a"], "required": True, "many": True},
        {"name": "opt", "type": "tag", "values": ["open", "decided"], "required": False},
        {"name": "choice", "type": "text", "required": False},
        {"name": "num", "type": "mention", "required": False},
    ]
    raw: dict[str, object] = {
        "id": "s", "title": "S", "part": part, "required": True, "guidance": "g",
        "settle": settle,
    }  # fmt: skip
    if part == "structured":
        raw |= {"holds": "list", "item": {"fields": fields}}
    return Section.model_validate(raw, strict=False)


def _field(**kw: object) -> Field:
    return Field.model_validate({"name": "r", "type": "ref", "required": True} | kw, strict=False)


def test_v9_is_the_default() -> None:
    assert D.version == 9


def test_v9_differs_from_v8_only_by_the_tdd_fields_settle_and_pending() -> None:
    v8, v9 = load_declaration(8).model_dump(), D.model_dump()
    assert (v8.pop("version"), v9.pop("version")) == (8, 9)
    added = {
        "design-summary": ["realizes"],
        "components": ["realizes"],
        "nfr-conformance": ["nfr"],
        "architecture-delta": ["driven_by", "contract"],
    }
    for dump in (v8, v9):
        for t in dump["document_types"]:
            for s in t["sections"]:
                if t["id"] != "tdd":
                    continue
                if s["id"] == "design-decisions":
                    assert (s["settle"] is not None) == (dump is v9)
                    s["settle"] = None
                    state = next(f for f in s["item"]["fields"] if f["name"] == "state")
                    assert state["values"] == (
                        ("pending", "decided") if dump is v9 else ("open", "decided")
                    )
                    state["values"] = ()
                if s["id"] in added:
                    s["item"]["fields"] = [
                        f for f in s["item"]["fields"] if f["name"] not in added[s["id"]]
                    ]
    assert v8 == v9


def test_a_ref_to_an_ancestor_section_loads() -> None:
    tdd = D.document_type("tdd")
    field = next(f for f in tdd.section("nfr-conformance").item.fields if f.name == "nfr")  # type: ignore[union-attr]
    assert field.targets == ("prd.nfrs", "frd.feature-nfrs")


def test_a_ref_to_a_type_that_is_not_an_ancestor_raises() -> None:
    from importlib import resources

    text = (resources.files("meridian.domain.docmodel") / "v9.yaml").read_text()
    bad = text.replace("to: [prd.nfrs, frd.feature-nfrs]", "to: [prd.nfrs, tdd.risks]")
    with pytest.raises(DeclarationError, match="'tdd' is not an ancestor of 'tdd'"):
        parse_declaration(bad)
    bad = text.replace(
        "to: prd.nfrs, required: false, stem", "to: tdd.risks, required: false, stem"
    )
    assert bad != text
    with pytest.raises(DeclarationError, match="'tdd' is not an ancestor of 'frd'"):
        parse_declaration(bad)


def test_targets_for_a_string_and_a_list() -> None:
    assert _field(to="frd.x").targets == ("frd.x",)
    assert _field(to=["a.x", "b.y"]).targets == ("a.x", "b.y")


@pytest.mark.parametrize(
    "kw",
    [
        {"to": ["a.x", "b"]},
        {"to": ["a.x"]},
        {"to": ["a.x", "b.y"], "stem": True},
        {"to": ["a.x", "b.y"], "type": "block"},
    ],
)
def test_a_bad_list_to_raises(kw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _field(**kw)


def test_a_valid_settle_parses() -> None:
    assert _section(SETTLE).settle is not None


@pytest.mark.parametrize(
    "change",
    [
        {"field": "missing"},
        {"field": "num"},
        {"field": "many"},
        {"field": "opt"},
        {"settled": "open"},
        {"settled": "nope"},
        {"open": "nope"},
        {"needs": []},
        {"needs": ["num"]},
        {"needs": ["missing"]},
    ],
)
def test_a_bad_settle_raises(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _section(SETTLE | change)


def test_settle_on_a_narrative_section_raises() -> None:
    with pytest.raises(ValidationError):
        _section(SETTLE, part="narrative")


def test_the_instructions_state_settle_conflict_and_the_list_ref() -> None:
    text = format_instructions(D, "tdd")
    assert (
        "An item stays `pending` until the owner settles it. "
        "When it becomes `decided`, fill `choice`, `rationale`. "
        "When the owner asks about an item that is `pending`, compare each alternative "
        "with the requirements, the NFRs and the constraints, and recommend one." in text
    )
    assert "raise a finding of class `conflict`, rated `blocking`, on the `chosen` item" in text
    assert (
        "the id of an item in the PRD's Product-wide NFRs or the parent's Feature-specific NFRs"
        in text
    )
