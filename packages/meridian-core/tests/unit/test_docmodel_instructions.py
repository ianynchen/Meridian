"""`format_instructions` over the synthetic declaration and v1."""

from docmodel_fixtures import SYNTHETIC

from meridian.application.assistants.prompts import (
    extract_system,
    prd_draft_system,
    review_system,
    revise_system,
)
from meridian.application.docmodel import (
    format_instructions,
    load_declaration,
    parse_declaration,
    review_criteria_part,
)

D = parse_declaration(SYNTHETIC)

EXPECTED_SAGA_INSTRUCTIONS = """\
You are writing a Saga.

It covers:
- the tale

It does not cover:
- the telling (that belongs in the frd)

Sections, in this order:
- Preface (required, narrative): Why the tale is told.
- Heroes (required, structured): Who acts.
  - label: NEW-1, NEW-2 and so on, each used once in your whole output. Refer to an item of this document by its label, also inside text. Meridian assigns the real ids and writes them in place of the labels.
  - name: text
  - epithets: text (optional) (one or more)
- Deeds (optional, structured): What was done, and how it is known.
  - label: NEW-1, NEW-2 and so on, each used once in your whole output. Refer to an item of this document by its label, also inside text. Meridian assigns the real ids and writes them in place of the labels.
  - hero: the label of an item in Heroes
  - proof: one of the criterion shapes
- Fellowships (optional, structured): Who leads whom.
  - leader: the label of an item in Heroes
  - members: the label of an item in Heroes (one or more)
- Riddles (optional, structured): What is not known.
  - riddle: text
  - weight: one of HEAVY, LIGHT

Criterion shapes:
- ritual: omen, rite
- tally: count

Kinds of review item:
- hunch: the agent proposed this

Ratings:
- halt: stops ratification
- nod: needs one acknowledgement
- note: no effect
A hunch whose weight is HEAVY is always halt.
This also holds for one about a whole section when any of its items matches.

When you raise a review item, give its kind, its rating, the section and item it \
is about, and a short note. Name the section that holds the item, and the item by its id; \
an item with no id yet, in a first draft, by its label. In a section whose items have no id or label, name the first item #1, \
the second #2, and so on. For a review item about a whole section, give no item.
"""


def test_instructions_for_the_synthetic_type() -> None:
    assert format_instructions(D, "saga") == EXPECTED_SAGA_INSTRUCTIONS


def test_child_type_names_its_parent_and_marks_system_sections() -> None:
    text = format_instructions(D, "ballad")
    assert text.startswith("You are writing a Ballad. Its parent is a Saga.")
    assert "- Origin (filled in by Meridian; do not write it)" in text
    assert "It does not cover:" not in text
    assert "Criterion shapes:" not in text


def test_every_declared_rule_of_v1_appears() -> None:
    text = format_instructions(load_declaration(6), "frd")
    for needle in (
        "Meridian assigns the real ids and writes them in place of the labels.",
        "behavioural: given, when, then",
        "A question whose class is ARCH-DETERMINING is always blocking.",
        "that belongs in the TDD (technical design document)",
        "- Parent PRD link (filled in by Meridian; do not write it)",
        "the id of an item in the parent's Goals & Success Metrics",
        "a #mention: # then a lowercase letter or digit, then lowercase letters, digits and hyphens, such as #search-api",
    ):
        assert needle in text, needle


def test_the_review_role_opens_with_reviewing() -> None:
    text = format_instructions(D, "ballad", reviewing=True)
    assert text.startswith("You are reviewing a Ballad. Its parent is a Saga.")


def test_no_role_carries_the_choice_rule() -> None:
    for reviewing in (False, True):
        assert "for each choice you made" not in format_instructions(D, "saga", reviewing=reviewing)


def test_the_choice_rule_is_in_the_draft_and_extract_prompts() -> None:
    rule = "for each choice you made"
    assert rule in prd_draft_system().replace("\n", " ")
    assert rule in extract_system().replace("\n", " ")
    assert rule not in review_system().replace("\n", " ")
    assert rule not in revise_system().replace("\n", " ")


def test_the_prd_criteria_part() -> None:
    text = review_criteria_part(load_declaration(11), "prd")
    assert text.startswith("Review criteria:\n- goals-fit:")
    assert "  - security:" in text and "  - cost:" in text and "  - observability:" not in text
    assert text.endswith(
        "Given in this document (never questioned): "
        "Business Problem, Current State, Product Description."
    )


def test_the_frd_criteria_part_lists_no_areas() -> None:
    text = review_criteria_part(load_declaration(11), "frd")
    assert "- testable:" in text
    assert not any(line.startswith("  - ") for line in text.splitlines())


def test_a_type_without_criteria_has_no_part() -> None:
    assert review_criteria_part(load_declaration(11), "low-level-tdd") == ""


def test_the_drafting_part_is_framed_for_the_author() -> None:
    text = review_criteria_part(load_declaration(11), "prd", drafting=True)
    assert text.startswith(
        "Before you finish, check what you wrote against these criteria. Skip a criterion"
        " about a part that this step does not write. Do not invent a fact to meet a"
        " criterion: raise an item instead. Keep what the owner stated; do not replace it"
        " to meet a criterion.\n- goals-fit:"
    )
    assert "Given in this document" not in text
    assert text.endswith(
        "\nContext sections: Business Problem, Current State, Product Description."
    )


def test_drafting_asks_about_touched_areas_in_one_advisory_item_and_never_writes_them() -> None:
    text = review_criteria_part(load_declaration(11), "prd", drafting=True)
    assert (
        "  Ask only about the areas that the input clearly touches. Ask them together in one"
        " question item, rated advisory, on the section where the answers go (not Open"
        " Questions), with no item, that lists each area and its question; add no Open"
        " Questions entry for them. Do not write a target, rule or assumption that the owner"
        " did not give."
    ) in text
    review = review_criteria_part(load_declaration(11), "prd")
    assert "Ask only about the areas" not in review


def test_drafting_tells_the_rounds_ask_an_area_and_details_writes_it_for_a_covering_type():
    text = review_criteria_part(load_declaration(), "tdd", drafting=True)
    assert (
        "The decide rounds ask an area with a real choice as a normal question. Design details"
        " writes one entry for each area."
    ) in text
    assert "Ask only about the areas that the input clearly touches" not in text
    prd = review_criteria_part(load_declaration(), "prd", drafting=True)
    assert "Ask only about the areas that the input clearly touches" in prd
    assert "The decide rounds ask" not in prd


def test_instructions_of_a_records_field() -> None:  # R2
    from docmodel_fixtures import RECORDS

    text = format_instructions(parse_declaration(RECORDS), "saga")
    assert (
        "  - terms: a list of records, each with the sub-fields below; the name of each "
        "record is unique in the item, a lowercase letter then lowercase letters, digits "
        "and underscores (such as add_entry). A replace writes every record of the field; "
        "copy the records you do not change exactly as they are. To delete a record, put its "
        "name in the `remove` list of the change; a replace that leaves out a record and does "
        "not list it is refused.\n"
        "    - name: text\n"
        "    - price: text\n"
        "    - witnesses: the label of an item in Heroes (optional) (one or more)\n"
        "    - seal: one of WAX, BLOOD (optional)\n"
    ) in text
