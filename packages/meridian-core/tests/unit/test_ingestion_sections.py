"""Section splitting and heading synonyms (spec §3).

A missing section must surface as `None`, never as an empty string: an empty field
would be written to the store and read as an answer.
"""

import pytest

from meridian.application.ingestion.sections import (
    FIELD_HEADINGS,
    REQUIRED_FIELDS,
    field_text,
    split_sections,
)


def test_level_two_headings_split() -> None:
    sections = split_sections("## Scenario\nA\n\n## Outcome\nB\n")
    assert [heading for heading, _ in sections] == ["Scenario", "Outcome"]
    assert field_text(sections, "scenario") == "A"
    assert field_text(sections, "outcome") == "B"


def test_level_three_heading_stays_in_its_section() -> None:
    sections = split_sections("## Outcome\nB\n### Detail\nmore\n")
    assert len(sections) == 1
    assert "### Detail" in sections[0][1]


def test_heading_inside_code_fence_does_not_split() -> None:
    body = "## Reasoning\nWhy:\n```md\n## Outcome\nnot a heading\n```\nend\n"
    sections = split_sections(body)
    assert len(sections) == 1
    assert "## Outcome" in sections[0][1]
    assert field_text(sections, "outcome") is None


def test_preamble_belongs_to_no_section() -> None:
    sections = split_sections("Intro text.\n\n## Outcome\nB\n")
    assert len(sections) == 1
    assert "Intro" not in sections[0][1]


def test_heading_match_ignores_case_and_outer_spaces() -> None:
    sections = split_sections("##   OUTCOME  \nB\n")
    assert field_text(sections, "outcome") == "B"


def test_two_headings_for_one_field_are_joined_in_order() -> None:
    sections = split_sections("## Risks accepted\nR\n\n## Consequences\nC\n")
    text = field_text(sections, "consequences")
    assert text is not None
    assert text.index("## Risks accepted") < text.index("R") < text.index("## Consequences")
    assert text.index("## Consequences") < text.index("C", text.index("## Consequences") + 15)


def test_whitespace_only_section_is_missing() -> None:
    sections = split_sections("## Outcome\n   \n\n## Reasoning\nR\n")
    assert field_text(sections, "outcome") is None


def test_required_fields_are_the_three_the_store_demands() -> None:
    assert REQUIRED_FIELDS == ("scenario", "outcome", "reasoning")


_PAIRS = [(field, heading) for field, headings in FIELD_HEADINGS.items() for heading in headings]


def test_spec_table_has_seventeen_synonyms() -> None:
    assert len(_PAIRS) == 17


@pytest.mark.parametrize(("field", "heading"), _PAIRS)
def test_every_spec_synonym_is_accepted(field: str, heading: str) -> None:
    sections = split_sections(f"## {heading}\ntext\n")
    assert field_text(sections, field) == "text"
