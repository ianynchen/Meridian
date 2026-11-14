"""The stored-content envelope, its canonical form and the content hash (spec §2)."""

from typing import Any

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
    assert not hasattr(view, "document_header")


def test_block_ids_cover_headers_blocks_and_items() -> None:
    assert stored().block_ids() == {"h-doc", "h-pre", "h-her", "b-1", "b-2", "b-3"}


def test_mint_block_id_is_unique_hex() -> None:
    a, b = mint_block_id(), mint_block_id()
    assert a != b
    assert len(a) == 32
    int(a, 16)
