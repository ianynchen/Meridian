"""Version 14 of the declaration: the TDD Cross-cutting Concerns section and criterion."""

from meridian.application.docmodel import check_document, load_declaration
from meridian.domain.docmodel import DocumentContent

D = load_declaration(14)
SECTION = "cross-cutting-concerns"
CRITERION = "cross-cutting"


def _without_new_parts(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    tdd = next(t for t in d["document_types"] if t["id"] == "tdd")
    tdd["sections"] = [s for s in tdd["sections"] if s["id"] != SECTION]
    tdd["review_criteria"] = [c for c in tdd["review_criteria"] if c["id"] != CRITERION]
    return d


def test_v14_is_version_14() -> None:
    assert D.version == 14


def test_v14_differs_from_v13_only_by_the_new_section_and_criterion() -> None:
    assert _without_new_parts(load_declaration(13)) == _without_new_parts(D)


def test_the_area_tag_takes_the_twelve_areas_in_order() -> None:
    item = D.document_type("tdd").section(SECTION).item
    assert item is not None
    area = {f.name: f for f in item.fields}["area"]
    assert area.values == tuple(a.id for a in D.quality_areas)
    assert len(area.values) == 12
    assert area.covers


def test_the_section_follows_nfr_conformance_and_the_criterion_follows_fits() -> None:
    tdd = D.document_type("tdd")
    ids = [s.id for s in tdd.sections]
    assert ids[ids.index("nfr-conformance") + 1] == SECTION
    assert tdd.section(SECTION).required
    crit = [c.id for c in tdd.review_criteria]
    assert crit[crit.index("fits") + 1] == CRITERION
    assert next(c for c in tdd.review_criteria if c.id == CRITERION).areas


def test_a_v13_shaped_tdd_gets_a_completeness_finding_and_does_not_raise() -> None:
    findings = check_document(
        D, DocumentContent(document_type="tdd", prefix="AB", narrative={}, structured={})
    )
    assert any(f.code == "section-missing" and f.section == SECTION for f in findings)
