"""The ratified PRD-import PRD and FRD (fixtures/prd-import.json) as eval input.

The FRD comes in two variants. `frd` is the FRD as ratified: D2-D6 are real defects in it, and
D7 is planted. `frd-clean` has all six fixed (D7 by leaving AC-PRI-018.1 as ratified).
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
    "D2": "The operator cannot cancel an import that is running, and nothing says what happens then.",
    "D3": "AC-PRI-008.2 restates the PRD goal metric of GOAL-PRI-002 (85% over at least 20 PRDs) as an acceptance criterion; it cannot be checked on one input.",
    "D4": "The 85% placement target is stated twice, in AC-PRI-008.2 and in NFR-PRI-000.2.",
    "D5": "NFR-PRI-000.3, AC-PRI-011.3, AC-PRI-012.2, AC-PRI-015.1 and AC-PRI-016.3 need a manual audit of at least 20 PRDs against their source files; they have no cheap or recorded measure.",
    "D6": "REQ-PRI-013 and AC-PRI-013.3 to AC-PRI-013.5 give the rule for choosing the nearest section, a design detail that belongs in the TDD.",
    "D7": "AC-PRI-018.1 says a Word (.docx) file is accepted, but REQ-PRI-018 refuses every file that is not Markdown or PDF.",
}  # fmt: skip

PRD_DEFECTS: dict[str, str] = {
    "P1": "GOAL-PRI-005 (share an imported PRD with customers by email) does not follow from the Business Problem, which is re-entering existing PRDs.",
    "P2": "NFR-PRI-005 names a reviewer, but Personas has only Operator.",
    "P3": "GOAL-PRI-002's success metric needs a manual audit of at least 20 PRDs; it has no cheap measure.",
    "P4": "The product receives uploaded files and sends their text to a model provider, but no NFR, non-goal or reason covers security or privacy.",
}  # fmt: skip

Variant = Literal["frd", "frd-clean"]
PrdVariant = Literal["prd-import", "prd-import-clean"]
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
    _add(content, _REQ, "REQ-PRI-021", feature="FEAT-PRI-01", statement=(
        "The operator can cancel a running import. Meridian then stops the run and keeps no"
        " partial PRD and no copy of the file."))  # fmt: skip
    _add(content, _AC, "AC-PRI-021.1", requirement="REQ-PRI-021", criterion=_behavioural(
        "an import is running",
        "the operator cancels it",
        "the run stops, no PRD exists, and Meridian keeps no copy of the file"))  # fmt: skip
    _delete(content, _AC, "AC-PRI-008.2")
    _item(content, _NFR, "NFR-PRI-000.2")["target"] = (
        "On a stored reference set of at least 20 real-world PRDs in varied formats, at least 85%"
        " of source statements are in the correct section (GOAL-PRI-002). An automated eval"
        " imports each PRD and a model judges each placement; the owner spot-checks 5 placements"
        " of each run. One source statement is one sentence or one table row."
    )
    _item(content, _NFR, "NFR-PRI-000.3")["target"] = (
        "On the same stored reference set, 0 source statements, images, diagrams and tables are"
        " absent from both the draft and the review items (GOAL-PRI-003). The automated eval"
        " checks that each one is in a draft block, quoted by a review item, or listed by"
        " location. One source statement is one sentence or one table row."
    )
    _item(content, _REQ, "REQ-PRI-013")["statement"] = (
        "For each source passage that the agent places in no section, Meridian raises one"
        " advisory review item on the nearest section of the draft. The item quotes the passage."
    )
    _delete(content, _AC, "AC-PRI-013.3", "AC-PRI-013.4", "AC-PRI-013.5")
    _delete(content, _AC, "AC-PRI-011.3", "AC-PRI-012.2", "AC-PRI-015.1", "AC-PRI-016.3")
    return content


def prd_content(variant: PrdVariant) -> dict[str, Any]:
    """A deep copy of the PRD content with the variant's patches applied."""
    content = copy.deepcopy(FIXTURE["prd"]["content"])
    if variant == "prd-import":
        _add(content, "goals", "GOAL-PRI-005",
            outcome="An operator can send an imported PRD to the customers it describes by email.",
            success_metric="100% of imported PRDs can be sent by email in one step.")  # fmt: skip
        _add(content, "nfrs", "NFR-PRI-005",
            statement="A reviewer sees each imported draft soon after the upload.",
            target="Within 1 hour of the upload for 100% of imports.")  # fmt: skip
        return content
    _item(content, "goals", "GOAL-PRI-002")["success_metric"] = (
        "On a stored reference set of at least 20 real-world PRDs in varied formats, at least 85%"
        " of source statements are placed in the correct section. An automated eval imports each"
        " PRD and a model judges each placement; the owner spot-checks 5 placements of each run."
    )
    _add(content, "nfrs", "NFR-PRI-006",
        statement="An uploaded file is untrusted input.",
        target="A file that cannot be parsed fails its import with a reason, and no content of a"
        " file is run as code, on 100% of imports.")  # fmt: skip
    _add(content, "nfrs", "NFR-PRI-007",
        statement="The text of an uploaded file goes only to the configured model provider.",
        target="No copy of the file or its text is kept after the import ends, on 100% of"
        " imports.")  # fmt: skip
    return content


# shortcut: load_prd and load_frd store content through the service's private revision builder; add a public import seam if a product feature needs one.
async def load_prd(
    service: AuthoringService, store: MeridianStore, content: dict[str, Any] | None = None
) -> UUID:
    """The PRD (as ratified, or `content`), stored as revision 1, reviewed and ratified."""
    prd = FIXTURE["prd"]
    doc = await service.create_document(
        doc_type="prd", title=prd["title"], prefix=prd["prefix"],
        brief_problem=prd["brief_problem"], brief_proposal=prd["brief_proposal"],
        actor=operator(),
    )  # fmt: skip
    rev = service._new_revision(
        uuid4(),
        doc.id,
        "prd",
        None,
        StoredContent.model_validate(content or prd["content"]),
        operator(),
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
