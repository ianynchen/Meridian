"""Write the control cases of the self-improving prompts from the fixtures of the evals.

Meridian ships them (`meridian/application/improvement/control/`). Run it again only when a fixture
or a defect changed: the blocks that a fixture adds get new ids each time.
Usage: `make_control_cases.py`.
"""

import json
import re
from pathlib import Path
from typing import Any

from frd_fixture import FIXTURE, FRD_DEFECTS, PRD_DEFECTS, frd_content, prd_content
from review_eval import DEFECTS, PRD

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
    ids = {
        item["label"]: str(stored["id"])
        for section, items in PRD["structured"].items()
        for item, stored in zip(items, content.structured[section], strict=True)
        if "label" in item
    }
    label = re.compile(rf"\b({'|'.join(ids)})\b")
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
        "defects": {k: label.sub(lambda m: ids[m[0]], v) for k, v in DEFECTS.items()},
        "documents": [document],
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
    ]


if __name__ == "__main__":
    CONTROL.mkdir(exist_ok=True)
    for case in cases():
        text = json.dumps(case, indent=2, ensure_ascii=False)
        (CONTROL / f"{case['name']}.json").write_text(text + "\n", encoding="utf-8")
