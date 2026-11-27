"""The one markdown assembly (document-storage §2) over the synthetic declaration."""

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.authoring.render import render_markdown
from meridian.application.docmodel import parse_declaration
from meridian.domain.authoring import StoredContent, normalize_markdown
from meridian.domain.docmodel.content import NarrativeBlock

D = parse_declaration(SYNTHETIC)


def block(block_id: str, markdown: str) -> NarrativeBlock:
    return NarrativeBlock(
        block_id=block_id,
        markdown=markdown,
        text=normalize_markdown(markdown, D.normalization),
        authored_by="agent:x",
    )


def saga() -> StoredContent:
    return StoredContent(
        document_type="saga",
        prefix="AB",
        document_header="h-doc",
        section_headers={
            "preface": "h-pre",
            "heroes": "h-her",
            "deeds": "h-dee",
            "fellowships": "h-fel",
            "riddles": "h-rid",
        },
        narrative={"preface": (block("p1", "Why **told**."), block("p2", "Because."))},
        structured={
            "heroes": (
                {
                    "block_id": "i1",
                    "authored_by": "agent:x",
                    "id": "HERO-AB-001",
                    "name": "**Ash**",
                    "epithets": ["the Old", "the *Grey*"],
                },
                {"block_id": "i2", "authored_by": "agent:x", "id": "HERO-AB-002", "name": "Birch"},
            ),
            "deeds": (
                {
                    "block_id": "i3",
                    "authored_by": "agent:x",
                    "id": "DEED-AB-001.1",
                    "hero": "HERO-AB-001",
                    "proof": {"shape": "ritual", "omen": "a comet", "rite": "a **vigil**"},
                },
            ),
        },
    )


AUTHORED = """\
<!-- mdid:h-doc -->
# Tale

<!-- mdid:h-pre -->
## Preface

<!-- mdid:p1 -->
Why **told**.

<!-- mdid:p2 -->
Because.

<!-- mdid:h-her -->
## Heroes

<!-- mdid:i1 -->
- id: HERO-AB-001; name: **Ash**; epithets: the Old, the *Grey*

<!-- mdid:i2 -->
- id: HERO-AB-002; name: Birch

<!-- mdid:h-dee -->
## Deeds

<!-- mdid:i3 -->
- id: DEED-AB-001.1; hero: HERO-AB-001; proof: ritual: omen=a comet, rite=a **vigil**

<!-- mdid:h-fel -->
## Fellowships

<!-- mdid:h-rid -->
## Riddles
"""


def test_authored_layer_is_the_full_expected_markdown() -> None:
    assert render_markdown(D, "Tale", saga()) == AUTHORED


def test_normalized_layer_drops_the_authored_emphasis() -> None:
    out = render_markdown(D, "Tale", saga(), layer="normalized")
    assert "Why told." in out
    assert "name: Ash;" in out
    assert "epithets: the Old, the *Grey*" in out  # only `strong` is declared strippable
    assert "rite=a vigil" in out
    assert "**" not in out
    # same structure, only text differs
    assert out.count("<!-- mdid:") == AUTHORED.count("<!-- mdid:")


def test_every_header_and_block_carries_a_marker() -> None:
    stored = saga()
    out = render_markdown(D, "Tale", stored)
    for block_id in stored.block_ids():
        assert f"<!-- mdid:{block_id} -->" in out


def test_ends_with_one_newline_and_is_deterministic() -> None:
    out = render_markdown(D, "Tale", saga())
    assert out.endswith("\n") and not out.endswith("\n\n")
    assert out == render_markdown(D, "Tale", saga())


def without_deeds_header() -> StoredContent:
    stored = saga()
    headers = {k: v for k, v in stored.section_headers.items() if k != "deeds"}
    return stored.model_copy(update={"section_headers": headers})


def test_authored_layer_tolerates_a_missing_section_header() -> None:
    out = render_markdown(D, "Tale", without_deeds_header())
    assert "## Deeds" in out and "mdid:h-dee" not in out


def test_normalized_layer_refuses_a_missing_section_header() -> None:
    with pytest.raises(ValueError, match="deeds"):
        render_markdown(D, "Tale", without_deeds_header(), layer="normalized")


def _lltdd():  # type: ignore[no-untyped-def]
    from docmodel_fixtures import _stored

    return _stored(
        "low-level-tdd",
        "PRI4",
        {
            "contract-details": [
                {"id": "CD-PRI4-02", "name": "cd", "contract": "CON-PRI-05", "detail": "d"}
            ],
            "design-decisions": [
                {
                    "id": "DD-PRI4-13",
                    "question": "q" * 150,
                    "state": "decided",
                    "alternatives": "a",
                    "rationale": "why",
                }
            ],
        },
    )


def _line(md: str, item_id: str) -> str:
    return next(ln for ln in md.splitlines() if f"id: {item_id}" in ln)


def test_a_block_outside_full_is_one_outline_line() -> None:
    from meridian.application.docmodel import load_declaration

    decl = load_declaration()
    md = render_markdown(decl, "T", _lltdd(), full={"blk-CD-PRI4-02"})
    assert _line(md, "DD-PRI4-13") == "- id: DD-PRI4-13; question: " + "q" * 100 + "…"
    assert "contract: CON-PRI-05" in _line(md, "CD-PRI4-02")
    assert "detail: d" in _line(md, "CD-PRI4-02")


def test_a_narrative_block_outside_full_is_its_first_100_chars() -> None:
    s = saga()
    md = render_markdown(D, "T", s, full={"p1"})
    assert "Why **told**.\n" in md
    assert "Why **told**.…" not in md  # p1 stays full
    assert "Because." in md  # shorter than 100: kept whole, then the ellipsis
    assert "Because.…" in md


def test_full_none_is_todays_render() -> None:
    s = saga()
    assert render_markdown(D, "T", s) == render_markdown(D, "T", s, full=None)


def test_an_outline_is_one_line_even_when_the_text_has_newlines() -> None:
    s = saga()
    s = s.model_copy(update={"narrative": {"preface": (block("p1", "one\n\ntwo"),)}})
    md = render_markdown(D, "T", s, full=set())
    assert "one two…" in md


def _oath_stored():  # type: ignore[no-untyped-def]
    from docmodel_fixtures import OATH

    s = saga()
    oath = {"block_id": "i9", "authored_by": "agent:x", **OATH}
    return s.model_copy(
        update={
            "structured": {**s.structured, "oaths": (oath,)},
            "section_headers": {**s.section_headers, "oaths": "h-oat"},
        }
    )


def test_render_puts_one_record_on_each_line() -> None:  # R2
    from docmodel_fixtures import RECORDS

    md = render_markdown(parse_declaration(RECORDS), "T", _oath_stored(), "normalized")
    assert (
        "<!-- mdid:i9 -->\n- id: OATH-AB-001; title: The bridge oath\n"
        "  - name: hold_bridge; price: a life; witnesses: HERO-AB-001; seal: WAX\n"
        "  - name: pay_toll; price: one coin\n"
    ) in md


def test_quotable_texts_hold_each_sub_field() -> None:  # R2
    from docmodel_fixtures import RECORDS

    from meridian.application.authoring.render import quotable_texts

    texts = quotable_texts(parse_declaration(RECORDS), _oath_stored())
    assert {"The bridge oath", "hold_bridge", "a life", "HERO-AB-001", "WAX", "one coin"} <= set(
        texts
    )
    assert not any(t.startswith(("{", "name:")) for t in texts)
