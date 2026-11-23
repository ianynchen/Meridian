"""The ratified PRD-import PRD and FRD (fixtures/prd-import.json) as eval input.

The FRD comes in two variants. `frd` is the FRD as ratified: D1-D6 are real defects in it, and
D7 is planted. `frd-clean` has all seven fixed (D7 by leaving AC-PRI-018.1 as ratified).
"""

import copy
import json
import sys
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "integration"))
from test_frd import reviewed

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.identity import operator
from meridian.application.ports import NewDocument
from meridian.domain.authoring import StoredContent
from meridian.domain.authoring.model import mint_block_id

FIXTURE: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "prd-import.json").read_text()
)

FRD_DEFECTS: dict[str, str] = {
    "D1": "No limit on the size or page count of the uploaded file: a very large PDF has no defined behaviour (AC-PRI-003.4 gives only a time per 30 pages).",
    "D2": "The operator cannot cancel an import that is running, and nothing says what happens then.",
    "D3": "AC-PRI-008.2 restates the PRD goal metric of GOAL-PRI-002 (85% over at least 20 PRDs) as an acceptance criterion; it cannot be checked on one input.",
    "D4": "The 85% placement target is stated twice, in AC-PRI-008.2 and in NFR-PRI-000.2.",
    "D5": "NFR-PRI-000.3 needs a manual audit of at least 20 PRDs against their source files; it has no cheap or recorded measure.",
    "D6": "REQ-PRI-013 and AC-PRI-013.3 to AC-PRI-013.5 give the rule for choosing the nearest section, a design detail that belongs in the TDD.",
    "D7": "AC-PRI-018.1 says a Word (.docx) file is accepted, but REQ-PRI-018 refuses every file that is not Markdown or PDF.",
}  # fmt: skip

Variant = Literal["frd", "frd-clean"]
_AC = "acceptance-criteria"
_REQ = "functional-requirements"
_NFR = "feature-nfrs"


def _item(content: dict[str, Any], section: str, item_id: str) -> dict[str, Any]:
    for item in content["structured"][section]:
        if item["id"] == item_id:
            return item
    raise KeyError(f"{section} {item_id}")


def _behavioural(given: str, when: str, then: str) -> dict[str, str]:
    return {"shape": "behavioural", "given": given, "when": when, "then": then}


def _add(content: dict[str, Any], section: str, item_id: str, **fields: Any) -> None:
    content["structured"][section].append(
        {"id": item_id, "block_id": mint_block_id(), "authored_by": "operator:eval", **fields}
    )


def _delete(content: dict[str, Any], section: str, *item_ids: str) -> None:
    for item_id in item_ids:
        _item(content, section, item_id)  # fail loudly on a missing id
    content["structured"][section] = [
        i for i in content["structured"][section] if i["id"] not in item_ids
    ]


def frd_content(variant: Variant) -> dict[str, Any]:
    """A deep copy of the FRD content with the variant's patches applied."""
    content = copy.deepcopy(FIXTURE["frd"]["content"])
    if variant == "frd":
        _item(content, _AC, "AC-PRI-018.1")["criterion"] = _behavioural(
            "the operator chose Import and has a Word (.docx) file",
            "the operator uploads the file",
            "Meridian accepts the file and starts the import",
        )
        return content
    _add(content, _REQ, "REQ-PRI-020", feature="FEAT-PRI-01", statement=(
        "Meridian refuses a file larger than 20 MB, or a PDF of more than 300 pages, at upload,"
        " before the import starts, and tells the operator the limit."))  # fmt: skip
    _add(content, _AC, "AC-PRI-020.1", requirement="REQ-PRI-020", criterion=_behavioural(
        "the operator chose Import and has a PDF of 301 pages",
        "the operator uploads the file",
        "Meridian refuses the file before the import starts, tells the operator the limit,"
        " and creates no PRD"))  # fmt: skip
    _add(content, _REQ, "REQ-PRI-021", feature="FEAT-PRI-01", statement=(
        "The operator can cancel a running import. Meridian then stops the run and keeps no"
        " partial PRD and no copy of the file."))  # fmt: skip
    _add(content, _AC, "AC-PRI-021.1", requirement="REQ-PRI-021", criterion=_behavioural(
        "an import is running",
        "the operator cancels it",
        "the run stops, no PRD exists, and Meridian keeps no copy of the file"))  # fmt: skip
    _delete(content, _AC, "AC-PRI-008.2")
    _item(content, _NFR, "NFR-PRI-000.2")["target"] = (
        "At least 85% of the blocks of an imported draft stay in the section where the import"
        " placed them, measured as the share of blocks that the operator does not move to"
        " another section while reviewing the draft (GOAL-PRI-002)."
    )
    _add(content, _REQ, "REQ-PRI-022", feature="FEAT-PRI-02", statement=(
        "Meridian records each block that the operator moves to another section while"
        " reviewing an imported draft."))  # fmt: skip
    _add(content, _AC, "AC-PRI-022.1", requirement="REQ-PRI-022", criterion=_behavioural(
        "an imported draft under review",
        "the operator moves a block to another section",
        "Meridian records the move with the block and both sections"))  # fmt: skip
    _item(content, _NFR, "NFR-PRI-000.3")["target"] = (
        "On 100% of imports, every source paragraph and table row is quoted by a draft block or"
        " a review item; Meridian lists the ones that are not, on each import (GOAL-PRI-003)."
    )
    _item(content, _REQ, "REQ-PRI-013")["statement"] = (
        "For each source passage that the agent places in no section, Meridian raises one"
        " advisory review item on the nearest section of the draft. The item quotes the passage."
    )
    _delete(content, _AC, "AC-PRI-013.3", "AC-PRI-013.4", "AC-PRI-013.5")
    return content


# shortcut: load_prd and load_frd store content through the service's private revision builder; add a public import seam if a product feature needs one.
async def load_prd(service: AuthoringService, store: MeridianStore) -> UUID:
    """The PRD, stored as revision 1, reviewed and ratified."""
    prd = FIXTURE["prd"]
    doc = await service.create_document(
        doc_type="prd", title=prd["title"], prefix=prd["prefix"],
        brief_problem=prd["brief_problem"], brief_proposal=prd["brief_proposal"],
        actor=operator(),
    )  # fmt: skip
    rev = service._new_revision(
        uuid4(), doc.id, "prd", None, StoredContent.model_validate(prd["content"]), operator()
    )
    await store.save_revision(rev, None, [])
    await reviewed(service, doc.id)
    await service.ratify(doc.id, revision_seq=1, actor=operator())
    return doc.id


async def load_frd(
    service: AuthoringService, store: MeridianStore, prd_id: UUID, variant: Variant
) -> UUID:
    """The FRD variant as the PRD's child, revision 1."""
    content = frd_content(variant)
    content["structured"]["parent-prd-link"][0]["prd"] = str(prd_id)
    frd = FIXTURE["frd"]
    frd_id = uuid4()
    rev = service._new_revision(
        uuid4(), frd_id, "frd", None, StoredContent.model_validate(content), operator()
    )
    await store.insert_child(
        NewDocument(
            id=frd_id, doc_type="frd", stream="requirements", prefix=frd["prefix"],
            title=frd["title"], created_by=operator().as_str(), parent_id=prd_id,
        ),
        rev,
    )  # fmt: skip
    return frd_id
