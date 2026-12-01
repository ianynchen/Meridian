"""Version 4 of the declaration: the blueprint is renamed TDD (DEC-0013).

The owner's ruling (2026-11-15): "Rename blueprint to TDD." v3 is frozen and still says
`blueprint`, so the rename lands as v4, and v4 changes only that wording.
"""

from meridian.application.docmodel import available_versions, format_instructions, load_declaration


def test_version_four_is_shipped() -> None:
    assert available_versions() == (
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        17,
        18,
        19,
    )
    assert load_declaration(4).version == 4


def test_v4_differs_from_v3_only_in_its_version_and_the_tdd_wording() -> None:
    v3, v4 = load_declaration(3).model_dump(), load_declaration(4).model_dump()
    assert (v3.pop("version"), v4.pop("version")) == (3, 4)
    for dump, name in ((v3, "blueprint"), (v4, "tdd")):
        for doc_type in dump["document_types"]:
            for elsewhere in doc_type["lane"]["does_not_belong"]:
                if elsewhere["goes_to"] == name:
                    elsewhere["goes_to"] = "<design document>"
            for section in doc_type["sections"]:
                section["guidance"] = (
                    (section["guidance"] or "")
                    .replace("TDD (technical design document)", "<design document>")
                    .replace("blueprint", "<design document>")
                )
    assert v3 == v4


def test_no_lane_of_v4_sends_anything_to_a_blueprint() -> None:
    for doc_type in load_declaration(4).document_types:
        assert "blueprint" not in {e.goes_to for e in doc_type.lane.does_not_belong}
    assert "blueprint" not in format_instructions(load_declaration(4), "frd").lower()


def test_the_frd_agent_is_told_the_tdd_is_a_technical_design_document() -> None:
    text = format_instructions(load_declaration(4), "frd")
    assert "that belongs in the TDD (technical design document)" in text
