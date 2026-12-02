"""Version 23 of the declaration (docs/components/research.md §4.5, Review): a TDD review
asks if the document follows its research."""

from meridian.application.docmodel import load_declaration, review_criteria_part

D = load_declaration()


def test_v23_is_the_default() -> None:
    assert D.version == 23


def test_v23_differs_from_v22_only_by_the_research_criterion_of_the_tdd() -> None:
    def without(version: int) -> dict:  # type: ignore[type-arg]
        d = load_declaration(version).model_dump(mode="json")
        d.pop("version")
        for doc_type in d["document_types"]:
            doc_type["review_criteria"] = [
                c for c in doc_type["review_criteria"] if c["id"] != "research"
            ]
        return d

    assert without(22) == without(23)
    has = {t.id for t in D.document_types if any(c.id == "research" for c in t.review_criteria)}
    # the PRD gets it with its research run (research.md §7, slice 4)
    assert has == {"tdd"}


def test_the_tdd_review_reads_the_research_criterion() -> None:
    part = " ".join(review_criteria_part(D, "tdd").split())
    assert "follow each claim's `use`" in part
    assert "rest on a claim" in part
