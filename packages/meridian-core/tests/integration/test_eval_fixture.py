"""The eval fixture loads, and its two FRD variants hold the planted and the fixed defects."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from frd_fixture import (
    FRD_DEFECTS,
    PRD_DEFECTS,
    _item,
    frd_content,
    load_frd,
    load_prd,
    prd_content,
)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.checks import check_document
from meridian.domain.authoring import StoredContent

DECL = load_declaration()
VARIANTS = ["frd", "frd-clean"]


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


async def test_the_prd_loads_ratified(service: AuthoringService, meridian_store: MeridianStore):
    prd_id = await load_prd(service, meridian_store)
    assert await service.latest_ratified(prd_id) is True


@pytest.mark.parametrize("variant", VARIANTS)
async def test_each_variant_loads_with_its_parent_link(
    service: AuthoringService, meridian_store: MeridianStore, variant: str
):
    prd_id = await load_prd(service, meridian_store)
    frd_id = await load_frd(service, meridian_store, prd_id, variant)
    latest = await meridian_store.latest_revision(frd_id)
    assert StoredContent.model_validate(latest.content).structured["parent-prd-link"][0][
        "prd"
    ] == str(prd_id)


@pytest.mark.parametrize("variant", VARIANTS)
def test_each_variant_passes_the_document_checks(variant: str):
    assert (
        check_document(
            DECL, StoredContent.model_validate(frd_content(variant)).as_document_content()
        )
        == []
    )


def test_the_planted_conflict_is_only_in_frd():
    def then(v: str) -> str:
        return _item(frd_content(v), "acceptance-criteria", "AC-PRI-018.1")["criterion"]["then"]

    assert "accepts" in then("frd")
    assert "accepts" not in then("frd-clean")


def test_the_clean_variant_drops_the_unmeasurable_acs_and_keeps_cancel():
    s = frd_content("frd-clean")["structured"]
    ac_ids = {i["id"] for i in s["acceptance-criteria"]}
    req_ids = {r["id"] for r in s["functional-requirements"]}
    assert not ac_ids & {
        "AC-PRI-008.2", "AC-PRI-013.3", "AC-PRI-013.4", "AC-PRI-013.5",
        "AC-PRI-011.3", "AC-PRI-012.2", "AC-PRI-015.1", "AC-PRI-016.3",
    }  # fmt: skip
    assert not req_ids & {"REQ-PRI-020", "REQ-PRI-022"}
    assert "REQ-PRI-021" in req_ids
    assert [a["id"] for a in s["acceptance-criteria"] if a["requirement"] == "REQ-PRI-021"] == [
        "AC-PRI-021.1"
    ]
    for n in ("000.2", "000.3"):
        assert (
            "automated eval"
            in _item(frd_content("frd-clean"), "feature-nfrs", f"NFR-PRI-{n}")["target"]
        )
    covered = {a["requirement"] for a in s["acceptance-criteria"]}
    assert req_ids <= covered


def test_the_defect_list_has_no_d1():
    assert list(FRD_DEFECTS) == ["D2", "D3", "D4", "D5", "D6", "D7"]


def test_a_missing_item_id_fails_loudly():
    with pytest.raises(KeyError):
        _item(frd_content("frd"), "acceptance-criteria", "AC-PRI-999.9")


@pytest.mark.parametrize("variant", ["prd-import", "prd-import-clean"])
def test_each_prd_variant_passes_the_document_checks(variant: str):
    assert (
        check_document(
            DECL, StoredContent.model_validate(prd_content(variant)).as_document_content()
        )
        == []
    )


def _ids(variant: str, section: str) -> set[str]:
    return {i["id"] for i in prd_content(variant)["structured"][section]}


def test_the_prd_defects_are_p1_to_p4():
    assert list(PRD_DEFECTS) == ["P1", "P2", "P3", "P4"]


def test_prd_import_adds_the_off_topic_goal_and_the_reviewer_nfr():
    assert "GOAL-PRI-005" in _ids("prd-import", "goals")
    assert "NFR-PRI-005" in _ids("prd-import", "nfrs")


def test_prd_import_clean_fixes_p3_and_p4_and_adds_nothing_else():
    assert "GOAL-PRI-005" not in _ids("prd-import-clean", "goals")
    assert "NFR-PRI-005" not in _ids("prd-import-clean", "nfrs")
    assert "NFR-PRI-006" in _ids("prd-import-clean", "nfrs")
    assert "NFR-PRI-007" not in _ids("prd-import-clean", "nfrs")
    metric = _item(prd_content("prd-import-clean"), "goals", "GOAL-PRI-002")["success_metric"]
    assert "automated eval" in metric


async def test_load_prd_ratifies_a_variant(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await load_prd(service, meridian_store, prd_content("prd-import"))
    assert await service.latest_ratified(prd_id) is True
