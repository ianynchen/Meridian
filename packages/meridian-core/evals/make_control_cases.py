"""Write the control cases of the self-improving prompts from the fixtures of the evals.

Meridian ships them (`meridian/application/improvement/control/`). Run it again only when a fixture
or a defect changed: the blocks that a fixture adds get new ids each time.
Usage: `make_control_cases.py [NAME ...]`: no name writes all cases.
"""

import json
import sys
from pathlib import Path
from typing import Any

from frd_fixture import (
    FIXTURE,
    FRD_DEFECTS,
    PRD_DEFECTS,
    _delete,
    _item,
    frd_content,
    prd_content,
)
from review_eval import DEFECTS, PRD, with_ids

from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent
from meridian.domain.authoring import build_first_draft

CONTROL = Path(__file__).parents[1] / "src" / "meridian" / "application" / "improvement" / "control"


def saved(of: dict[str, Any], content: dict[str, Any]) -> dict[str, Any]:
    fields = ("doc_type", "title", "prefix", "brief_problem", "brief_proposal")
    return {**{name: of[name] for name in fields}, "content": content}


def order_tracker() -> dict[str, Any]:
    """The defects name an item by its label in the fixture; here each gets the id of the item."""
    content, _ = build_first_draft(load_declaration(), "prd", "ACME", PRD, agent().as_str())
    document = {
        "doc_type": "prd",
        "title": "Order Tracker",
        "prefix": "ACME",
        "brief_problem": "Clerks cannot see which customer orders are late.",
        "brief_proposal": "Show every order's state and flag the late ones.",
        "content": content.model_dump(mode="json"),
    }
    return {
        "name": "order-tracker",
        "use": "check",
        "defects": with_ids(DEFECTS, content),
        "documents": [document],
    }


# PRD, FRD and TDD of trial 7, the first complete TDD that a review read.
TDD_FIXTURE = Path(__file__).parent / "fixtures" / "import-tdd.json"

TDD_DEFECTS: dict[str, str] = {
    "T1": "FLOW-PRI-04 does not say what happens when the cancel request itself fails (a network error or an API restart), although REQ-PRI-006 needs it.",
    "T2": "The design has no rule that keeps a prefix unique, and does not say which imports hold a prefix, so two PRDs can get one prefix or a failed import blocks the retry (REQ-PRI-001).",
    "T3": "CON-PRI-05 and CON-PRI-06 give the import job no way to read the title and the prefix of its hidden PRD, which the item ids need.",
    "T4": "The operation complete_import of CON-PRI-06 gets no run id, but it must check and end the run.",
    "T5": "The operation apply_proposals of CON-PRI-05 accepts a proposed block in a section that the gap list does not have, against REQ-PRI-007 and REQ-PRI-009.",
    "T6": "Upload text in the unplaced list goes into the later FRD and TDD runs, and no text says that the prompts of these runs mark it as data and never obey it, and no test covers it (NFR-PRI-003).",
}  # fmt: skip


def cut(text: str, part: str, new: str = "") -> str:
    assert text.count(part) == 1, part  # fail loudly when the fixture changed
    return text.replace(part, new)


def import_tdd() -> dict[str, Any]:
    """T1 to T5 are findings that the owner accepted. The TDD had settled T6 (DD-PRI-39 and the
    texts that rest on it), so it is planted again. The fixture's block id of the key-flows heading
    is made up: gitleaks took the random one for a key."""
    fixture = json.loads(TDD_FIXTURE.read_text(encoding="utf-8"))
    content = fixture["tdd"]["content"]
    _delete(content, "design-decisions", "DD-PRI-39")
    delta = _item(content, "architecture-delta", "DELTA-PRI-018")
    delta["to"] = cut(delta["to"], " enclosed as data")
    (unplaced,) = (
        operation
        for operation in _item(content, "contracts", "CON-PRI-07")["operations"]
        if operation["name"] == "read_unplaced"
    )
    unplaced["output"] = cut(unplaced["output"], ", each enclosed as data")
    (conformance,) = (
        item for item in content["structured"]["nfr-conformance"] if item["nfr"] == "NFR-PRI-003"
    )
    conformance["how"] = (
        "Import sessions have no tools and no web, and each prompt marks upload text as data."
        " The authoring service owns the safe enclosure of verbatim text. A prompt"
        " cannot guarantee model behaviour. Thus a test must prove that the import sessions do not"
        " obey upload instructions."
    )
    (flow,) = (i for i in content["structured"]["key-flows"] if i["id"] == "FLOW-PRI-07")
    flow["steps"] = cut(flow["steps"], "holds the whole list as data", "holds the whole list")
    # the release tests of upload instructions are for the import only
    checks = content["narrative"]["rollout"][2]
    for form in ("text", "markdown"):
        checks[form] = cut(
            checks[form],
            "instruction and recipient tests on each backend that serves import or later runs"
            " (NFR-PRI-003, NFR-PRI-004)",
            "instruction tests on each backend that serves import (NFR-PRI-003), and the recipient"
            " tests on each backend that serves import or later runs (NFR-PRI-004)",
        )
    both = "Run the NFR-PRI-003 and NFR-PRI-004 tests on each backend that serves import or later runs."
    (risk,) = (r for r in content["structured"]["risks"] if both in r["mitigation"])
    risk["mitigation"] = cut(
        risk["mitigation"],
        both,
        "Run the NFR-PRI-003 tests on each backend that serves import, and the NFR-PRI-004 tests"
        " on each backend that serves import or later runs.",
    )
    (security,) = (
        c for c in content["structured"]["cross-cutting-concerns"] if c["area"] == "security"
    )
    security["entry"] = cut(
        security["entry"], "upload text is data", "each import prompt marks upload text as data"
    )
    return {
        "name": "import-tdd",
        "use": "learn",
        "defects": TDD_DEFECTS,
        "documents": [
            saved(of, of["content"]) for of in (fixture[t] for t in ("prd", "frd", "tdd"))
        ],
    }


def cases() -> list[dict[str, Any]]:
    prd, frd = FIXTURE["prd"], FIXTURE["frd"]
    return [
        {
            "name": "import-prd",
            "use": "learn",
            "defects": PRD_DEFECTS,
            "documents": [saved(prd, prd_content("prd-import"))],
        },
        {
            "name": "import-frd",
            "use": "learn",
            "defects": FRD_DEFECTS,
            "documents": [saved(prd, prd["content"]), saved(frd, frd_content("frd"))],
        },
        order_tracker(),
        import_tdd(),
    ]


if __name__ == "__main__":
    CONTROL.mkdir(exist_ok=True)
    found = {case["name"]: case for case in cases()}
    names = sys.argv[1:] or list(found)
    if unknown := [name for name in names if name not in found]:
        sys.exit(f"unknown case: {', '.join(unknown)}; known: {', '.join(found)}")
    for case in (found[name] for name in names):
        text = json.dumps(case, indent=2, ensure_ascii=False)
        (CONTROL / f"{case['name']}.json").write_text(text + "\n", encoding="utf-8")
