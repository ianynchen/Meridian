"""Version 12 of the declaration: sharper PRD, FRD and TDD criteria (review-fitness §8)."""

from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel.model import Declaration

D = load_declaration(12)


def test_v12_is_version_12() -> None:
    assert D.version == 12


def _criteria(decl: Declaration, t: str) -> dict[str, str]:
    return {c.id: c.question for c in decl.document_type(t).review_criteria}


def test_v12_differs_from_v11_only_by_four_criteria() -> None:
    v11, v12 = load_declaration(11), D
    changed = {
        (t.id, cid)
        for t in v12.document_types
        for cid, q in _criteria(v12, t.id).items()
        if q != _criteria(v11, t.id)[cid]
    }
    assert changed == {
        ("prd", "goals-fit"),
        ("frd", "delivers"),
        ("frd", "paths"),
        ("frd", "testable"),
        ("tdd", "meets"),
    }
    for t in v12.document_types:
        for cid, q in _criteria(v12, t.id).items():
            assert cid in _criteria(v11, t.id)
            assert q.startswith(_criteria(v11, t.id)[cid])  # each change only adds a sentence
    a, b = v11.model_dump(mode="json"), v12.model_dump(mode="json")
    for d in (a, b):
        d.pop("version")
        for t in d["document_types"]:
            t.pop("review_criteria")
    assert a == b


def test_the_new_questions() -> None:
    assert "ships as written and still does not reach it" in _criteria(D, "prd")["goals-fit"]
    assert "a delay, a gate, a cap or a skip" in _criteria(D, "frd")["delivers"]
    assert "no PRD goal or NFR needs" in _criteria(D, "frd")["delivers"]
    assert "more than one role" in _criteria(D, "frd")["paths"]
    assert "after the user leaves" in _criteria(D, "frd")["paths"]
    assert "one example on each side of the line" in _criteria(D, "frd")["testable"]
    assert "a delay, a gate, a cap or a skip" in _criteria(D, "tdd")["meets"]
