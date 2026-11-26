"""Item hashes and cites of a revision (low-level TDD slice 1, Task 3)."""

from meridian.application.docmodel import cite_ids, load_declaration
from meridian.domain.authoring import StoredContent, item_hashes

D = load_declaration(10)
RULES = D.normalization


def stored(document_type: str = "tdd", **structured: list[dict[str, object]]) -> StoredContent:
    """Content with the given sections; each item gets an author and (unless it has one) a
    block id."""
    return StoredContent(
        document_type=document_type,
        prefix="ACME",
        document_header="h-doc",
        section_headers={},
        narrative={},
        structured={
            section: tuple(
                {"block_id": f"b-{section}-{n}", "authored_by": "human:op", **item}
                for n, item in enumerate(items)
            )
            for section, items in structured.items()
        },
    )


def contract(description: str, block_id: str = "b-1") -> StoredContent:
    item = {"id": "CON-ACME-01", "block_id": block_id, "description": description}
    return stored(contracts=[item])


def test_whitespace_keeps_the_hash():
    assert item_hashes(contract("a  b"), RULES) == item_hashes(contract("a b"), RULES)


def test_block_id_is_not_hashed():
    assert item_hashes(contract("a b", "b-1"), RULES) == item_hashes(contract("a b", "b-2"), RULES)


def test_a_text_change_changes_the_hash():
    assert item_hashes(contract("a b"), RULES) != item_hashes(contract("a c"), RULES)


def test_items_without_id_are_left_out():
    content = stored(
        contracts=[{"id": "CON-ACME-01", "description": "x"}],
        risks=[{"risk": "R.", "mitigation": "M."}],
    )
    assert list(item_hashes(content, RULES)) == ["CON-ACME-01"]


def test_cites_of_a_low_level_tdd():
    content = stored(
        "low-level-tdd",
        **{
            "parent-tdd-link": [{"tdd": "t", "component": "COMP-ACME-01"}],
            "design-summary": [
                {"summary": "S.", "realizes": ["REQ-ACME-001"], "follows": ["DD-ACME-01"]}
            ],
            "contract-details": [{"contract": "CON-ACME-01", "detail": "D."}],
            "architecture-delta": [
                {
                    "id": "DELTA-ACME-001",
                    "parent_entry": "DELTA-ACME-001",
                    "contract": "CON-ACME-01",
                    "driven_by": ["REQ-ACME-001"],
                }
            ],
        },
    )
    assert cite_ids(D, D.document_type("low-level-tdd"), content) == [
        "COMP-ACME-01",
        "CON-ACME-01",
        "DD-ACME-01",
        "DELTA-ACME-001",
    ]


def test_a_type_with_no_parent_cites_nothing():
    assert cite_ids(D, D.document_type("prd"), stored("prd")) == []


def test_item_hash_changes_when_one_record_changes():  # R2
    from docmodel_fixtures import OATH

    def oath(price: str) -> StoredContent:
        terms = [OATH["terms"][0], {**OATH["terms"][1], "price": price}]
        return stored("saga", oaths=[{**OATH, "terms": terms}])

    assert item_hashes(oath("one coin"), RULES) == item_hashes(oath("one  coin"), RULES)
    assert item_hashes(oath("one coin"), RULES) != item_hashes(oath("two coins"), RULES)
