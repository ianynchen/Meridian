"""Version 30 of the declaration (MERIDIAN-233): the PRD and the FRD record their decisions."""

from meridian.application.docmodel import load_declaration, settle_section
from meridian.application.sweep import is_deciding


def test_v30_is_the_default() -> None:
    assert load_declaration().version == 30


def test_prd_and_frd_decide_in_v30() -> None:
    decl = load_declaration(30)
    for type_id, pattern in (("prd", "PD-{prefix}-NN"), ("frd", "FD-{prefix}-NN")):
        doc_type = decl.document_type(type_id)
        section = settle_section(doc_type)
        assert section is not None and section.id == "decisions"
        assert section.item is not None and section.item.id_pattern == pattern
        assert is_deciding(doc_type)


def test_v29_prd_does_not_decide() -> None:
    assert not is_deciding(load_declaration(29).document_type("prd"))
