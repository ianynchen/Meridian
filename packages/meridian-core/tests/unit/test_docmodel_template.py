"""`render_template` and `empty_content` over the synthetic declaration."""

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import (
    check_document,
    empty_content,
    parse_declaration,
    render_template,
)
from meridian.domain.docmodel import UnknownDocumentType

D = parse_declaration(SYNTHETIC)

EXPECTED_SAGA_TEMPLATE = """\
# Saga

## Preface

_Why the tale is told._

## Heroes

_Who acts._

Each item: id (HERO-{prefix}-NNN), name, epithets (optional).

## Deeds

_What was done, and how it is known._

Each item: id (DEED-{prefix}-NNN.N), hero, proof.

## Fellowships

_Who leads whom._

Each item: leader, members.

## Riddles

_What is not known._

Each item: riddle, weight (one of HEAVY, LIGHT).
"""

EXPECTED_BALLAD_TEMPLATE = """\
# Ballad

## Origin

_The saga it comes from. Filled in by Meridian._

One item: hero, place (optional).

## Verses

_What is sung._

Each item: id (VERSE-{prefix}-NNN), line.
"""


def test_render_template_for_the_synthetic_type() -> None:
    assert render_template(D, "saga") == EXPECTED_SAGA_TEMPLATE
    assert render_template(D, "ballad") == EXPECTED_BALLAD_TEMPLATE


def test_empty_content_fails_only_its_required_sections() -> None:
    findings = check_document(D, empty_content(D, "saga", "AB"))
    assert [(f.code, f.section, f.item, f.field) for f in findings] == [
        ("section-missing", "preface", None, None),
        ("section-missing", "heroes", None, None),
    ]


def test_unknown_type_raises() -> None:
    with pytest.raises(UnknownDocumentType):
        render_template(D, "epic")
    with pytest.raises(UnknownDocumentType):
        empty_content(D, "epic", "AB")


def test_template_names_the_sub_fields_of_a_records_field() -> None:  # R2
    from docmodel_fixtures import RECORDS

    assert (
        "Each item: id (OATH-{prefix}-NNN), title, terms (records of name, price, "
        "witnesses (optional), seal (one of WAX, BLOOD, optional))."
    ) in render_template(parse_declaration(RECORDS), "saga")
