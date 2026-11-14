"""The stored-content envelope, its canonical form and the content hash (spec §2)."""

from typing import Any

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import check_document, load_declaration, parse_declaration
from meridian.domain.authoring import (
    StoredContent,
    canonical_form,
    content_hash,
    mint_block_id,
    normalize_markdown,
)
from meridian.domain.docmodel import Normalization
from meridian.domain.docmodel.content import NarrativeBlock

D = parse_declaration(SYNTHETIC)
RULES = D.normalization  # the synthetic fixture strips only strong


def stored(
    markdown: str = "A **bold** claim.",
    by: str = "agent:x",
    hero_name: str = "Ash",
    rules: Normalization = RULES,
) -> StoredContent:
    return StoredContent(
        document_type="saga",
        prefix="AB",
        document_header="h-doc",
        section_headers={"preface": "h-pre", "heroes": "h-her"},
        narrative={
            "preface": (
                NarrativeBlock(
                    block_id="b-1",
                    markdown=markdown,
                    text=normalize_markdown(markdown, rules),
                    authored_by=by,
                ),
            )
        },
        structured={
            "heroes": (
                {
                    "block_id": "b-2",
                    "authored_by": by,
                    "id": "HERO-AB-001",
                    "name": hero_name,
                    "epithets": ["the **Old**"],
                },
            ),
            "deeds": (
                {
                    "block_id": "b-3",
                    "authored_by": by,
                    "id": "DEED-AB-001.1",
                    "hero": "HERO-AB-001",
                    "proof": {"shape": "ritual", "omen": "a **comet**", "rite": "a vigil"},
                },
            ),
        },
    )


def test_emphasis_only_difference_keeps_the_hash() -> None:
    v1 = load_declaration(1).normalization
    assert content_hash(stored("A claim.", rules=v1), v1) == content_hash(
        stored("A *claim*.", rules=v1), v1
    )
    assert content_hash(stored(hero_name="Ash"), RULES) == content_hash(
        stored(hero_name="**Ash**"), RULES
    )


def test_authorship_is_not_content() -> None:
    assert content_hash(stored(by="agent:x"), RULES) == content_hash(stored(by="human:y"), RULES)


def test_a_text_change_moves_the_hash() -> None:
    base = content_hash(stored(), RULES)
    assert content_hash(stored("A different claim."), RULES) != base
    assert content_hash(stored(hero_name="Birch"), RULES) != base


def test_canonical_form_excludes_provenance_and_markdown_and_normalizes_fields() -> None:
    form: dict[str, Any] = canonical_form(stored(), RULES)
    assert form["narrative"]["preface"] == [{"block_id": "b-1", "text": "A bold claim."}]
    item = form["structured"]["heroes"][0]
    assert "authored_by" not in item
    assert item["epithets"] == ["the Old"]
    assert form["structured"]["deeds"][0]["proof"]["omen"] == "a comet"
    assert form["document_header"] == "h-doc"
    assert form["section_headers"] == {"preface": "h-pre", "heroes": "h-her"}


def test_hash_is_sha256_hex() -> None:
    digest = content_hash(stored(), RULES)
    assert len(digest) == 64
    int(digest, 16)


def test_as_document_content_drops_headers_and_passes_checks() -> None:
    view = stored().as_document_content()
    assert view.review_items == ()
    assert check_document(D, view) == []
    assert view.narrative == stored().narrative
    assert view.structured == stored().structured


def test_block_ids_cover_headers_blocks_and_items() -> None:
    assert stored().block_ids() == {"h-doc", "h-pre", "h-her", "b-1", "b-2", "b-3"}


def test_mint_block_id_is_unique_hex() -> None:
    a, b = mint_block_id(), mint_block_id()
    assert a != b
    assert len(a) == 32
    int(a, 16)


BLOCK: dict[str, Any] = {"block_id": "b", "markdown": "m", "text": "m", "authored_by": "a"}


def envelope(narrative: dict[str, Any], structured: dict[str, Any]) -> StoredContent:
    return StoredContent(
        document_type="saga",
        prefix="AB",
        document_header="h",
        section_headers={},
        narrative=narrative,
        structured=structured,
    )


@pytest.mark.parametrize("missing", ["block_id", "text", "authored_by"])
def test_a_narrative_block_must_be_complete(missing: str) -> None:
    block = {k: v for k, v in BLOCK.items() if k != missing}
    with pytest.raises(ValueError, match=missing):
        envelope({"preface": [block]}, {})


@pytest.mark.parametrize("key", ["block_id", "authored_by"])
@pytest.mark.parametrize("bad", ["absent", 7])
def test_a_structured_item_needs_string_meta(key: str, bad: object) -> None:
    item: dict[str, object] = {"block_id": "b", "authored_by": "a", "id": "X"}
    if bad == "absent":
        del item[key]
    else:
        item[key] = bad
    with pytest.raises(ValueError, match=key):
        envelope({}, {"heroes": [item]})


def test_identifiers_pass_through_raw() -> None:
    item = {"block_id": "b_*x*_", "authored_by": "a", "id": "HERO_*a*_1", "name": "N"}
    form = canonical_form(envelope({}, {"heroes": [item]}), RULES)
    assert form["structured"]["heroes"][0]["id"] == "HERO_*a*_1"
    assert form["structured"]["heroes"][0]["block_id"] == "b_*x*_"


def two_blocks(order: tuple[str, str]) -> StoredContent:
    blocks = [{**BLOCK, "block_id": i, "text": i} for i in order]
    return envelope({"preface": blocks}, {})


def test_block_order_moves_the_hash() -> None:
    assert content_hash(two_blocks(("a", "b")), RULES) != content_hash(
        two_blocks(("b", "a")), RULES
    )


def test_section_insertion_order_does_not_move_the_hash() -> None:
    one = {"block_id": "x", "authored_by": "a", "id": "I1"}
    two = {"block_id": "y", "authored_by": "a", "id": "I2"}
    a = envelope({}, {"heroes": [one], "deeds": [two]})
    b = envelope({}, {"deeds": [two], "heroes": [one]})
    assert content_hash(a, RULES) == content_hash(b, RULES)
