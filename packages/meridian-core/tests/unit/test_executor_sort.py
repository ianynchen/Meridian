"""The sort of the executor pass's questions in a plan review (docs/components/plan.md §5.3):
the pile `parent` sends a gap of the design to the design."""

from meridian.application.assistants.review import _builder_sort
from meridian.application.docmodel import load_declaration
from meridian.domain.authoring import StoredContent

D = load_declaration()
PLAN = StoredContent(
    document_type="plan",
    prefix="LIB3",
    document_header="h",
    section_headers={"work-orders": "hw", "plan-summary": "hs"},
    narrative={},
    structured={
        "work-orders": (
            {"block_id": "wo1", "authored_by": "agent:x", "id": "WO-LIB3-01", "title": "Renew"},
        ),
    },
)
ASKED = [{"question": "Q?", "why": "W.", "block": "wo1", "work_order": "WO-LIB3-01"}]


def sort(entry: dict[str, object]) -> tuple[list[str], list[dict[str, object]]]:
    found, raised = _builder_sort(
        ASKED, [{"n": 1, **entry}], [], D.normalization, PLAN, D.document_type("plan")
    )
    return [f.message for f in found], raised


def test_a_parent_entry_raises_a_blocking_finding_for_the_design_item() -> None:
    problems, [item] = sort({"pile": "parent", "parent_item": "MOD-LIB3-02", "call": "Refuse."})
    assert problems == []
    assert (item["rating"], item["parent_item"], item["section"], item["item"]) == (
        "blocking", "MOD-LIB3-02", "work-orders", "WO-LIB3-01",
    )  # fmt: skip
    assert item["note"] == "[plannable] Q? W. Proposed call: Refuse."


def test_a_parent_entry_needs_its_parent_item() -> None:
    for missing in ({}, {"parent_item": None}, {"parent_item": "  "}):
        problems, raised = sort({"pile": "parent", **missing})
        assert problems == ["question 1: a parent entry needs its parent_item"] and raised == []


def test_an_agent_call_stays_on_the_work_order() -> None:
    problems, [item] = sort({"pile": "agent-call", "call": "Any name."})
    assert problems == [] and item["rating"] == "advisory" and "parent_item" not in item


def test_a_plan_has_no_owner_pile() -> None:
    problems, raised = sort({"pile": "owner", "call": None})
    assert problems == ["question 1: the pile owner is not for this document"] and raised == []
