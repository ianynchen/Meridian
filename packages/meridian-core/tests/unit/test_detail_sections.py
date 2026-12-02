"""The sections whose items get the run "Draft details" (journey §6): the features of an
FRD. Intent (plan page, 2026-12-01): each work order of a plan showed the button, because
a work order also names items of its parent; the run drafts requirements for a feature, so
it must not start on a work order."""

from meridian.application.authoring.service import detail_sections
from meridian.application.docmodel import load_declaration

D = load_declaration()


def test_only_the_features_of_an_frd_have_details() -> None:
    assert detail_sections(D.document_type("frd")) == {"features"}


def test_a_plan_and_a_design_have_none() -> None:
    for type_id in ("prd", "tdd", "low-level-tdd", "plan"):
        assert detail_sections(D.document_type(type_id)) == set(), type_id
