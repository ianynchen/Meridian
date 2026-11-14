"""The markdown normalizer and paragraph splitting (spec §2: content identity).

The rule set comes from the declaration, so the table runs against v1's rules
and the selectable-rules test against a made-up one.
"""

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import DeclarationError, load_declaration, parse_declaration
from meridian.domain.authoring import normalize_markdown, split_paragraphs
from meridian.domain.docmodel import Normalization

V1 = load_declaration(1).normalization

CASES = [
    ("the cost is **unbounded** drift", "the cost is unbounded drift"),
    ("a *subtle* _point_", "a subtle point"),
    ("~~gone~~ kept", "gone kept"),
    ("run `uv run *not emphasis*` now", "run `uv run *not emphasis*` now"),
    ("see [the **spec**](https://x.y/spec)", "see [the spec](https://x.y/spec)"),
    ("spaced   out\n\ttext", "spaced out text"),
    ("snake_case_name stays", "snake_case_name stays"),
]


@pytest.mark.parametrize(("markdown", "text"), CASES)
def test_normalize(markdown: str, text: str) -> None:
    assert normalize_markdown(markdown, V1) == text


@pytest.mark.parametrize(("markdown", "text"), CASES)
def test_normalize_is_idempotent(markdown: str, text: str) -> None:
    once = normalize_markdown(markdown, V1)
    assert normalize_markdown(once, V1) == once


def test_rules_are_selectable() -> None:
    rules = parse_declaration(SYNTHETIC).normalization
    assert rules.strip == ("strong",)
    assert normalize_markdown("*italics* and **bold**", rules) == "*italics* and bold"


def test_no_rules_only_collapses_whitespace() -> None:
    assert normalize_markdown(" **a**  b ", Normalization(strip=())) == "**a** b"


def test_v1_declares_the_rules() -> None:
    assert load_declaration().normalization.strip == ("emphasis", "strong", "strikethrough")


def test_unknown_rule_is_a_declaration_error() -> None:
    mutated = SYNTHETIC.replace("strip: [strong]", "strip: [ruthless]")
    with pytest.raises(
        DeclarationError, match=r"normalization\.strip\[0\]: Input should be 'emphasis'"
    ):
        parse_declaration(mutated)


def test_split_paragraphs() -> None:
    assert split_paragraphs("one\n\ntwo\n\n\nthree\n") == ["one", "two", "three"]
    assert split_paragraphs("  \n\n") == []


@pytest.mark.parametrize(
    ("markdown", "text"),
    [
        ("**a *b* c**", "a b c"),
        ("**a *b**", "a *b"),
        ("*a*b*", "ab*"),
        ("*a* *b*", "a b"),
        ("``code *x*`` and *y*", "``code *x*`` and y"),
        ("`unterminated *x* ", "`unterminated x"),
    ],
)
def test_adversarial_cases_are_idempotent(markdown: str, text: str) -> None:
    once = normalize_markdown(markdown, V1)
    assert once == text
    assert normalize_markdown(once, V1) == once


def test_strong_only_keeps_nested_emphasis() -> None:
    rules = Normalization(strip=("strong",))
    once = normalize_markdown("**a *b* c**", rules)
    assert once == "a *b* c"
    assert normalize_markdown(once, rules) == once


def test_bare_url_excludes_trailing_markers() -> None:
    assert normalize_markdown("**https://x.y/a_b_c**", V1) == "https://x.y/a_b_c"
    assert normalize_markdown("*see https://x.y/a_b*", V1) == "see https://x.y/a_b"


def test_input_sentinels_do_not_corrupt_restoration() -> None:
    hostile = "0 and `code` **b**"
    assert normalize_markdown(hostile, V1) == "0 and `code` b"
