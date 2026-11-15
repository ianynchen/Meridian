"""Version 3 of the declaration: strikethrough is content.

The owner's ruling (2026-11-15): striking a requirement out must count as a change. v2
strips strikethrough, so `~~MUST encrypt~~` and `MUST encrypt` have one normalized text
and one content hash. v3 stops stripping it, and that is the only change. To remove a
requirement or a section, the author deletes the block; a struck-out block is still
content.
"""

from itertools import count

import pytest

from meridian.application.docmodel import available_versions, format_instructions, load_declaration
from meridian.domain.authoring import build_first_draft, content_hash, normalize_markdown
from meridian.domain.docmodel import Declaration


def test_latest_is_version_three() -> None:
    assert available_versions() == (1, 2, 3)
    assert load_declaration().version == 3
    assert load_declaration(3).version == 3


def test_v3_differs_from_v2_only_in_its_version_and_strikethrough() -> None:
    v2, v3 = load_declaration(2).model_dump(), load_declaration(3).model_dump()
    assert (v2.pop("version"), v3.pop("version")) == (2, 3)
    assert v2.pop("normalization") == {"strip": ("emphasis", "strong", "strikethrough")}
    assert v3.pop("normalization") == {"strip": ("emphasis", "strong")}
    assert v2 == v3


@pytest.mark.parametrize(("version", "struck_is_a_change"), [(2, False), (3, True)])
def test_striking_text_out_is_a_change_only_from_v3(version: int, struck_is_a_change: bool) -> None:
    rules = load_declaration(version).normalization
    struck, plain = (normalize_markdown(m, rules) for m in ("~~MUST encrypt~~", "MUST encrypt"))
    assert (struck != plain) is struck_is_a_change


def _hash_of_business_problem(declaration: Declaration, paragraph: str) -> str:
    mint = count()
    stored, _ = build_first_draft(
        declaration, "prd", "ACME",
        {"narrative": {"business-problem": [paragraph]}}, "agent:x",
        mint=lambda: f"b{next(mint)}",
    )  # fmt: skip
    return content_hash(stored, declaration.normalization)


@pytest.mark.parametrize(("version", "struck_is_a_change"), [(2, False), (3, True)])
def test_a_struck_requirement_hashes_differently_only_from_v3(
    version: int, struck_is_a_change: bool
) -> None:
    d = load_declaration(version)
    struck = _hash_of_business_problem(d, "~~MUST encrypt~~ at rest.")
    plain = _hash_of_business_problem(d, "MUST encrypt at rest.")
    assert (struck != plain) is struck_is_a_change


def test_emphasis_and_strong_are_still_presentation_in_v3() -> None:
    rules = load_declaration(3).normalization
    assert normalize_markdown("*MUST* __encrypt__ **at** _rest_", rules) == "MUST encrypt at rest"
    assert normalize_markdown("~~MUST *encrypt*~~", rules) == "~~MUST encrypt~~"


def test_the_agent_instructions_are_unchanged_by_v3() -> None:
    # The instructions do not describe normalization, so v3 tells the agent nothing new.
    for doc_type in ("prd", "frd"):
        assert format_instructions(load_declaration(3), doc_type) == format_instructions(
            load_declaration(2), doc_type
        )
