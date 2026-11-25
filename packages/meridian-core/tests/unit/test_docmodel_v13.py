"""Version 13 of the declaration: TDD decide-first (reuses, not_built, sharper criteria)."""

from meridian.application.docmodel import load_declaration

D = load_declaration(13)
NEW_FIELDS = (("solution-options", "reuses"), ("design-summary", "not_built"))
TDD_CRITERIA = {"simplest", "component-cut", "failure", "meets"}


def test_v13_is_version_13() -> None:
    assert D.version == 13


def test_v13_differs_from_v12_only_by_the_listed_changes() -> None:
    a, b = load_declaration(12).model_dump(mode="json"), D.model_dump(mode="json")
    for d in (a, b):
        d.pop("version")
        tdd = next(t for t in d["document_types"] if t["id"] == "tdd")
        for section, name in NEW_FIELDS:
            item = next(s for s in tdd["sections"] if s["id"] == section)["item"]
            item["fields"] = [f for f in item["fields"] if f["name"] != name]
        d["quality_areas"] = [x for x in d["quality_areas"] if x["id"] != "privacy"]
        tdd["review_criteria"] = [c for c in tdd["review_criteria"] if c["id"] not in TDD_CRITERIA]
    assert a == b


def test_the_new_fields() -> None:
    tdd = D.document_type("tdd")
    for section, name in NEW_FIELDS:
        item = tdd.section(section).item
        assert item is not None
        field = {f.name: f for f in item.fields}[name]
        assert field.type == "text"
        assert not field.required


def test_the_tdd_criteria() -> None:
    q = {c.id: c.question for c in D.document_type("tdd").review_criteria}
    assert "shallow component" in q["component-cut"]
    assert "a list kept by hand in two places" in q["component-cut"]
    assert "one realistic failure in production" in q["failure"]
    assert "blocking" in q["failure"]
    assert "already does each part" in q["simplest"]
    assert (
        "Making the work more thorough, robust, or explicit is not a consequence" in q["simplest"]
    )


def test_the_reused_components_check() -> None:
    tdd = D.document_type("tdd")
    q = {c.id: c.question for c in tdd.review_criteria}
    assert "what does it store, log or send" in q["meets"]
    areas = {a.id: a.question for a in D.quality_areas}
    assert "data that a requirement limits" in areas["privacy"]
