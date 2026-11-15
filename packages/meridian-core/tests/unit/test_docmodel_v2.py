"""Version 2 of the declaration: an open major item refuses ratification.

The owner's ruling (2026-11-15) removed the one acknowledgement that let open major items
through. v1 is frozen and still says "acknowledge", so the ruling lands as v2, and v2 is
the only change: what the agent is told about `major` must match what the gate does.
"""

from meridian.application.docmodel import available_versions, format_instructions, load_declaration


def test_latest_is_version_two() -> None:
    assert available_versions() == (1, 2)
    assert load_declaration().version == 2
    assert load_declaration(2).version == 2


def test_a_major_item_refuses_ratification_in_v2() -> None:
    assert [(r.id, r.ratification) for r in load_declaration(2).ratings] == [
        ("blocking", "refuse"),
        ("major", "refuse"),
        ("advisory", "none"),
    ]


def test_v2_differs_from_v1_only_in_its_version_and_the_major_rating() -> None:
    # Nothing else may ride the bump: the kinds and ratings are the thread CHECK
    # vocabulary, so a change there is a schema change, not a declaration edit.
    v1, v2 = load_declaration(1).model_dump(), load_declaration(2).model_dump()
    assert (v1.pop("version"), v2.pop("version")) == (1, 2)
    v1_ratings, v2_ratings = list(v1.pop("ratings")), list(v2.pop("ratings"))
    major_v1, major_v2 = v1_ratings.pop(1), v2_ratings.pop(1)
    assert v1_ratings == v2_ratings
    assert v1 == v2
    assert (major_v1["id"], major_v2["id"]) == ("major", "major")
    assert major_v2["ratification"] == "refuse"
    assert major_v2["meaning"] == "It matters. Ratification is refused while the item is open."


def test_the_agent_is_no_longer_told_majors_need_an_acknowledgement() -> None:
    for doc_type in ("prd", "frd"):
        text = format_instructions(load_declaration(2), doc_type)
        assert "acknowledg" not in text.lower(), doc_type
        assert "- major: It matters. Ratification is refused while the item is open." in text
    # v1 is frozen: its instructions still say what v1 said.
    assert "acknowledgement" in format_instructions(load_declaration(1), "prd")
