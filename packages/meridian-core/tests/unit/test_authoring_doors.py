"""`_new_door_findings`: a door failure the base already has does not refuse a save
(a normalization-rule change must not wedge a document on blocks nobody touched)."""

from docmodel_fixtures import SYNTHETIC

from meridian.application.authoring.service import _door_findings, _new_door_findings
from meridian.application.docmodel import parse_declaration
from meridian.domain.authoring import StoredContent

RULES = parse_declaration(SYNTHETIC).normalization


def content(name: str) -> StoredContent:
    return StoredContent(
        document_type="saga",
        prefix="AB",
        document_header="# Saga",
        section_headers={},
        narrative={},
        structured={
            "heroes": (
                {"id": "HERO-AB-001", "name": name, "block_id": "b1", "authored_by": "agent:m"},
            )
        },
    )


FORGED = "Text.\n# Fake Title"


def test_a_door_failure_the_base_already_has_does_not_refuse() -> None:
    before = content(FORGED)
    assert _door_findings(before, RULES)  # the fixture really trips the door
    assert _new_door_findings(before, before, RULES) == []


def test_a_new_door_failure_still_refuses() -> None:
    findings = _new_door_findings(content(FORGED), content("Ash"), RULES)
    assert [f.code for f in findings] == ["door-forgery"]
