"""The strict declaration parser (`meridian.application.docmodel.loader`).

One test per rule. Each mutates `SYNTHETIC` by string replacement — never by
re-serialising — so the mutation is visible in the test and nothing else
changes.
"""

import pydantic
import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import DeclarationError, parse_declaration
from meridian.domain.docmodel import UnknownDocumentType


def test_parses_the_synthetic_declaration() -> None:
    d = parse_declaration(SYNTHETIC)
    assert d.version == 7
    assert tuple(t.id for t in d.document_types) == ("saga", "ballad")
    saga = d.document_type("saga")
    deeds = saga.section("deeds")
    assert deeds.item is not None
    assert deeds.item.fields[0].covers is True
    assert deeds.item.fields[1].type == "shape"
    assert d.document_type("ballad").section("origin").populated_by == "system"
    assert saga.section("heroes").populated_by == "agent"
    assert tuple(s.id for s in d.criterion_shapes) == ("ritual", "tally")
    assert d.forced_ratings[0].rating == "halt"


def test_unknown_key_is_an_error() -> None:
    mutated = SYNTHETIC.replace('required: true, guidance: "Why', 'requried: true, guidance: "Why')
    with pytest.raises(DeclarationError, match=r"sections\[0\]: unknown key 'requried'"):
        parse_declaration(mutated)


def test_repeated_key_is_an_error() -> None:
    with pytest.raises(DeclarationError, match="duplicate key"):
        parse_declaration(SYNTHETIC + "version: 8\n")


def test_missing_key_is_an_error() -> None:
    mutated = SYNTHETIC.replace("    title: Saga\n", "")
    with pytest.raises(DeclarationError, match="document_types.saga: missing key 'title'"):
        parse_declaration(mutated)


def test_duplicate_section_id() -> None:
    mutated = SYNTHETIC.replace(
        "- id: riddles\n        title: Riddles", "- id: heroes\n        title: Riddles"
    )
    with pytest.raises(DeclarationError, match="duplicate section id 'heroes'"):
        parse_declaration(mutated)


def test_narrative_section_with_an_item() -> None:
    mutated = SYNTHETIC.replace(
        'guidance: "Why the tale is told."}', 'guidance: "Why the tale is told.", holds: list}'
    )
    with pytest.raises(DeclarationError, match="narrative section takes no 'holds'"):
        parse_declaration(mutated)


def test_structured_section_without_an_item() -> None:
    mutated = SYNTHETIC.replace(
        """        holds: table
        item:
          fields:
            - {name: riddle, type: text, required: true}
            - {name: weight, type: tag, values: [HEAVY, LIGHT], required: true}
""",
        "",
    )
    with pytest.raises(DeclarationError, match="structured section needs 'holds' and 'item'"):
        parse_declaration(mutated)


def test_tag_without_values() -> None:
    mutated = SYNTHETIC.replace("values: [HEAVY, LIGHT], ", "")
    with pytest.raises(DeclarationError, match="tag needs 'values'"):
        parse_declaration(mutated)


def test_ref_to_unknown_section() -> None:
    mutated = SYNTHETIC.replace(
        "{name: hero, type: ref, to: heroes,", "{name: hero, type: ref, to: villains,"
    )
    with pytest.raises(DeclarationError, match="unknown section 'villains'"):
        parse_declaration(mutated)


def test_ref_to_a_section_without_ids() -> None:
    mutated = SYNTHETIC.replace(
        "{name: hero, type: ref, to: heroes,", "{name: hero, type: ref, to: riddles,"
    )
    with pytest.raises(DeclarationError, match="'riddles' has no id_pattern"):
        parse_declaration(mutated)


def test_cross_document_ref_must_name_the_parent() -> None:
    mutated = SYNTHETIC.replace("to: saga.heroes", "to: ballad.origin")
    with pytest.raises(DeclarationError, match="'ballad' is not the parent"):
        parse_declaration(mutated)


def test_unknown_parent() -> None:
    mutated = SYNTHETIC.replace("parent: saga", "parent: epic")
    with pytest.raises(DeclarationError, match="unknown parent 'epic'"):
        parse_declaration(mutated)


def test_goes_to_outside_the_closed_set() -> None:
    mutated = SYNTHETIC.replace("goes_to: frd", "goes_to: memo")
    with pytest.raises(DeclarationError, match="'memo' is not a document type"):
        parse_declaration(mutated)


def test_a_retired_type_name_is_allowed_only_up_to_its_last_version() -> None:
    # "blueprint" became "tdd" (DEC-0013): frozen v1-v3 keep loading, a later version may not.
    for version, allowed in ((3, True), (4, False)):
        mutated = SYNTHETIC.replace("version: 7", f"version: {version}").replace(
            "goes_to: frd", "goes_to: blueprint"
        )
        if allowed:
            parse_declaration(mutated)
        else:
            with pytest.raises(DeclarationError, match="'blueprint' is not a document type"):
                parse_declaration(mutated)


def test_forced_rating_names_must_exist() -> None:
    mutated = SYNTHETIC.replace("rating: halt}", "rating: stop}")
    with pytest.raises(DeclarationError, match=r"forced_ratings\[0\]: unknown rating 'stop'"):
        parse_declaration(mutated)


def test_forced_rating_value_must_be_a_declared_tag() -> None:
    mutated = SYNTHETIC.replace("equals: HEAVY", "equals: HUGE")
    with pytest.raises(DeclarationError, match="'HUGE' is not a value of weight"):
        parse_declaration(mutated)


def test_empty_shape() -> None:
    mutated = SYNTHETIC.replace("tally: [count]", "tally: []")
    with pytest.raises(DeclarationError, match="criterion_shapes.tally: needs at least one field"):
        parse_declaration(mutated)


def test_version_must_be_a_positive_integer() -> None:
    mutated = SYNTHETIC.replace("version: 7", 'version: "7"')
    with pytest.raises(DeclarationError, match="version: must be a positive integer"):
        parse_declaration(mutated)


def test_not_a_mapping() -> None:
    with pytest.raises(DeclarationError, match="declaration: must be a mapping"):
        parse_declaration("- a\n- b\n")


def test_unknown_document_type_lists_the_declared_ones() -> None:
    d = parse_declaration(SYNTHETIC)
    with pytest.raises(UnknownDocumentType, match="saga, ballad"):
        d.document_type("epic")


def test_forced_rating_on_a_list_tag_is_an_error() -> None:
    mutated = SYNTHETIC.replace(
        "- {name: weight, type: tag, values: [HEAVY, LIGHT], required: true}",
        "- {name: weight, type: tag, values: [HEAVY, LIGHT], required: true, many: true}",
    )
    with pytest.raises(DeclarationError, match="a forced rating needs a single tag"):
        parse_declaration(mutated)


def test_covers_on_a_cross_document_ref_is_an_error() -> None:
    mutated = SYNTHETIC.replace(
        "{name: hero, type: ref, to: saga.heroes, required: true}",
        "{name: hero, type: ref, to: saga.heroes, required: true, covers: true}",
    )
    with pytest.raises(DeclarationError, match="'covers' needs a same-document ref"):
        parse_declaration(mutated)


def test_an_explicit_id_key_is_refused() -> None:
    mutated = SYNTHETIC.replace(
        "  saga:\n    title: Saga", "  saga:\n    id: hacked\n    title: Saga"
    )
    with pytest.raises(
        DeclarationError, match="document_types.saga: 'id' is injected from the key"
    ):
        parse_declaration(mutated)


def test_duplicate_ids_in_list_form_are_an_error() -> None:
    # The keyed YAML form cannot repeat a key, but a list can repeat an id.
    text = """\
version: 1
normalization: {strip: []}
criterion_shapes: {}
item_kinds:
  hunch: "a hunch"
ratings:
  halt: {ratification: refuse, meaning: "stops"}
document_types:
  - id: saga
    title: Saga
    parent: null
    created_from: brief
    lane: {belongs: ["x"], does_not_belong: []}
    sections:
      - {id: preface, title: Preface, part: narrative, required: true, guidance: "Why."}
  - id: saga
    title: Saga again
    parent: null
    created_from: brief
    lane: {belongs: ["x"], does_not_belong: []}
    sections:
      - {id: preface, title: Preface, part: narrative, required: true, guidance: "Why."}
"""
    with pytest.raises(DeclarationError, match="duplicate document type 'saga'"):
        parse_declaration(text)


def test_duplicate_field_names_are_an_error() -> None:
    mutated = SYNTHETIC.replace(
        "- {name: name, type: text, required: true}",
        "- {name: name, type: text, required: true}\n            - {name: name, type: text, required: false}",
    )
    with pytest.raises(DeclarationError, match="duplicate field 'name'"):
        parse_declaration(mutated)


def test_a_reserved_field_name_is_an_error() -> None:
    mutated = SYNTHETIC.replace(
        "- {name: name, type: text, required: true}",
        "- {name: id, type: text, required: true}",
    )
    with pytest.raises(DeclarationError, match="'id' is a reserved field name"):
        parse_declaration(mutated)


def test_models_are_frozen() -> None:
    section = parse_declaration(SYNTHETIC).document_type("saga").sections[0]
    with pytest.raises(pydantic.ValidationError):
        section.title = "Renamed"  # type: ignore[misc]
