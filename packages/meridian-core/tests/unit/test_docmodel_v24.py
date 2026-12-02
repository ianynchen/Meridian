"""Version 24 of the declaration (docs/components/research.md §16): a PRD review asks if
the PRD follows its research, as a TDD review does since v23."""

from meridian.application.docmodel import load_declaration, review_criteria_part

D = load_declaration()


def test_v24_is_the_default() -> None:
    assert D.version == 24


def test_v24_differs_from_v23_only_by_the_research_criterion_of_the_prd() -> None:
    def without(version: int) -> dict:  # type: ignore[type-arg]
        d = load_declaration(version).model_dump(mode="json")
        d.pop("version")
        for doc_type in d["document_types"]:
            if doc_type["id"] == "prd":
                doc_type["review_criteria"] = [
                    c for c in doc_type["review_criteria"] if c["id"] != "research"
                ]
        return d

    assert without(23) == without(24)
    has = {t.id for t in D.document_types if any(c.id == "research" for c in t.review_criteria)}
    assert has == {"prd", "tdd"}


def test_the_prd_review_reads_the_research_criterion() -> None:
    part = " ".join(review_criteria_part(D, "prd").split())
    assert "follow each claim's `use`" in part
    assert "comparable products" in part
