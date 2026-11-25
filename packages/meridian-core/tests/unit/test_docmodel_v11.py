"""Version 11 of the declaration: quality areas, review criteria and the fitness classes."""

import json

import pytest

from meridian.application.docmodel import DeclarationError, load_declaration, parse_declaration
from meridian.domain.docmodel.model import ReviewCriterion

D = load_declaration(11)


def test_v11_is_version_11() -> None:
    assert D.version == 11


def test_v11_differs_from_v10_only_by_the_listed_changes() -> None:
    v10, v11 = load_declaration(10).model_dump(mode="json"), D.model_dump(mode="json")
    assert (v10.pop("version"), v11.pop("version")) == (10, 11)
    assert (v10.pop("quality_areas"), bool(v11.pop("quality_areas"))) == ([], True)
    question = next(k["meaning"] for k in v11["item_kinds"] if k["id"] == "question")
    assert question.endswith("or it asks on the section where the answer goes.")
    v10["item_kinds"] = [k for k in v10["item_kinds"] if k["id"] not in ("finding", "question")]
    v11["item_kinds"] = [k for k in v11["item_kinds"] if k["id"] not in ("finding", "question")]
    assert v10.pop("finding_classes") == ["ambiguous", "conflict", "missing"]
    assert v11.pop("finding_classes") == [
        "ambiguous", "conflict", "missing", "weak", "redundant", "out-of-lane"
    ]  # fmt: skip
    for t in (*v10["document_types"], *v11["document_types"]):
        t.pop("review_criteria")
    frd10 = next(t for t in v10["document_types"] if t["id"] == "frd")
    frd11 = next(t for t in v11["document_types"] if t["id"] == "frd")
    line = frd11["lane"]["does_not_belong"].pop()
    assert line["goes_to"] == "tdd" and "algorithms" in line["what"]
    ac10 = next(s for s in frd10["sections"] if s["id"] == "acceptance-criteria")
    ac11 = next(s for s in frd11["sections"] if s["id"] == "acceptance-criteria")
    assert ac11["guidance"].startswith(ac10["guidance"] + " Each one checks a direct outcome")
    ac11["guidance"] = ac10["guidance"]
    assert v10 == v11
    meaning = next(
        k["meaning"] for k in D.model_dump(mode="json")["item_kinds"] if k["id"] == "finding"
    )
    assert (
        meaning
        == "A problem in the document: in its text, or in how well it does its job (FR-2.2)."
    )


def test_the_quality_areas() -> None:
    assert [a.id for a in D.quality_areas] == [
        "security", "privacy", "availability", "reliability", "performance", "data-integrity",
        "observability", "extensibility", "operability", "compatibility", "usability", "cost",
    ]  # fmt: skip
    assert [a.id for a in D.quality_areas if "prd" in a.types] == [
        "security", "privacy", "availability", "performance", "usability", "cost"
    ]  # fmt: skip
    assert all("tdd" in a.types for a in D.quality_areas)


def test_the_criteria_ids() -> None:
    def ids(t: str) -> list[str]:
        return [c.id for c in D.document_type(t).review_criteria]

    assert ids("prd") == ["goals-fit", "scope", "quality-areas", "roles", "assumptions"]
    assert ids("frd") == ["delivers", "paths", "testable", "lane"]
    assert ids("tdd") == ["options", "meets", "simplest", "component-cut", "failure", "fits"]
    assert ids("low-level-tdd") == []
    assert [(t.id, c.id) for t in D.document_types for c in t.review_criteria if c.areas] == [
        ("prd", "quality-areas")
    ]


@pytest.mark.parametrize("n", range(1, 11))
def test_older_versions_still_load(n: int) -> None:
    d = load_declaration(n)
    assert d.quality_areas == ()
    assert all(t.review_criteria == () for t in d.document_types)


def _dump() -> dict:
    return D.model_dump(mode="json")


def test_an_area_naming_an_unknown_type_is_refused() -> None:
    bad = _dump()
    bad["quality_areas"][0]["types"] = ["nope"]
    with pytest.raises(DeclarationError, match="'nope' is not a document type"):
        parse_declaration(_yaml(bad))


def test_a_duplicate_criterion_id_is_refused() -> None:
    bad = _dump()
    prd = bad["document_types"][0]
    prd["review_criteria"].append(ReviewCriterion(id="scope", question="q").model_dump())
    with pytest.raises(DeclarationError, match="duplicate criterion id 'scope'"):
        parse_declaration(_yaml(bad))


def test_a_duplicate_area_id_is_refused() -> None:
    bad = _dump()
    bad["quality_areas"].append(bad["quality_areas"][0])
    with pytest.raises(DeclarationError, match="duplicate quality area 'security'"):
        parse_declaration(_yaml(bad))


def _yaml(data: dict) -> str:
    return json.dumps(data)  # JSON is YAML
