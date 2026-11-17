"""Version 7 of the declaration: the high-level TDD type (high-level-tdd.md §1)."""

from meridian.application.docmodel import check_document, load_declaration
from meridian.application.docmodel.template import empty_content

D = load_declaration()

SECTIONS = [
    "parent-frd-link",
    "solution-options",
    "design-summary",
    "current-architecture",
    "components",
    "key-flows",
    "contracts",
    "design-decisions",
    "nfr-conformance",
    "rollout",
    "risks",
    "open-questions",
    "architecture-delta",
]


def test_v7_is_the_default() -> None:
    assert D.version == 7


def test_v7_differs_from_v6_only_by_the_tdd_type_and_its_forced_rating() -> None:
    v6, v7 = load_declaration(6).model_dump(), D.model_dump()
    assert (v6.pop("version"), v7.pop("version")) == (6, 7)
    v7["document_types"] = tuple(t for t in v7["document_types"] if t["id"] != "tdd")
    v7["forced_ratings"] = tuple(r for r in v7["forced_ratings"] if r["document_type"] != "tdd")
    assert v6 == v7


def test_tdd_sections_in_order() -> None:
    assert [s.id for s in D.document_type("tdd").sections] == SECTIONS


def test_tdd_parent_and_origin() -> None:
    tdd = D.document_type("tdd")
    assert (tdd.parent, tdd.created_from) == ("frd", "parent")


def test_tdd_has_no_dotted_covers_ref() -> None:
    for section in D.document_type("tdd").sections:
        for f in section.item.fields if section.item else ():
            assert not (f.covers and f.to and "." in f.to), (section.id, f.name)


def test_arch_determining_question_is_blocking_on_tdd() -> None:
    assert any(
        (r.document_type, r.section, r.field, r.equals, r.rating)
        == ("tdd", "open-questions", "class", "ARCH-DETERMINING", "blocking")
        for r in D.forced_ratings
    )


def test_empty_tdd_content_checks() -> None:
    found = check_document(D, empty_content(D, "tdd", "ACME"))
    assert found and {f.code for f in found} <= {"section-missing"}
