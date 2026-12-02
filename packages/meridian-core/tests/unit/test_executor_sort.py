"""The sort of the executor pass's questions in a plan review (docs/components/plan.md §5.3):
the pile `owner` asks the owner about a gap, the pile `parent` sends a fault of the design
to the design."""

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


def test_the_agent_calls_of_a_plan_are_one_list_item() -> None:
    problems, [item] = sort({"pile": "agent-call", "call": "Any\nname."})
    assert problems == []
    assert (item["kind"], item["rating"], item["section"], item["item"]) == (
        "question", "advisory", "plan-summary", None,
    )  # fmt: skip
    note = str(item["note"])
    assert note.startswith("The agent's calls\n\n")
    # the page shows check boxes and "Keep the selected calls", not Accept
    assert "Tick the calls that you keep" in note and "Accept keeps" not in note
    assert note.endswith("\n1. WO-LIB3-01: Q? → Call: Any name.")  # one line for each call


def test_an_asked_entry_raises_nothing_and_needs_a_known_item() -> None:
    # A new session asks an old question in other words (MERIDIAN-121).
    found, raised = _builder_sort(
        ASKED, [{"n": 1, "pile": "asked", "item": "t1"}], [], D.normalization, PLAN,
        D.document_type("plan"), {"t1"},
    )  # fmt: skip
    assert (found, raised) == ([], [])
    for item in ("t2", None):
        problems, raised = sort({"pile": "asked", "item": item})
        assert problems[0].startswith("question 1: an asked entry needs the id of an open")
        assert raised == []


def test_an_owner_entry_raises_a_blocking_question_with_its_home() -> None:
    # A gap of the design is a question for the owner, not a finding that opens the design.
    problems, [item] = sort({"pile": "owner", "call": "Refuse.", "home": "design"})
    assert problems == []
    assert (item["kind"], item["rating"], item["item"]) == ("question", "blocking", "WO-LIB3-01")
    assert item["note"] == "[plannable] Q? W. Proposed call: Refuse.\n\nHome: design"
    assert "parent_item" not in item and "class" not in item


def test_an_owner_entry_needs_its_home() -> None:
    for missing in ({}, {"home": None}, {"home": "elsewhere"}):
        problems, raised = sort({"pile": "owner", "call": None, **missing})
        assert problems == ["question 1: an owner entry needs its home: design or plan"]
        assert raised == []
