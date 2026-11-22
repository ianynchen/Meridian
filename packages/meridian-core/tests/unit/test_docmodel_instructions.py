"""`format_instructions` over the synthetic declaration and v1."""

from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import format_instructions, load_declaration, parse_declaration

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
  - label: a short label of your own, such as G1; refer to items of this document by their label. Meridian assigns the real ids.
  - name: text
  - epithets: text (optional) (one or more)
- Deeds (optional, structured): What was done, and how it is known.
  - label: a short label of your own, such as G1; refer to items of this document by their label. Meridian assigns the real ids.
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

Raise a review item for each choice you made that the operator's input does not \
support and that the operator should decide: its kind, its rating, the section and item it \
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
        "refer to items of this document by their label. Meridian assigns the real ids.",
        "behavioural: given, when, then",
        "A question whose class is ARCH-DETERMINING is always blocking.",
        "that belongs in the TDD (technical design document)",
        "- Parent PRD link (filled in by Meridian; do not write it)",
        "the id of an item in the parent's Goals & Success Metrics",
        "a #mention: # then a lowercase letter or digit, then lowercase letters, digits and hyphens, such as #search-api",
    ):
        assert needle in text, needle
