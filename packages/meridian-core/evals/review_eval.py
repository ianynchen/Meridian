"""E1: does the review find planted defects, and how much else does it raise?

Round 1 reviews a PRD with five planted defects. Round 2 fixes D3 by an operator edit and
saves revision 2 (the save closes the items on the edited block as `edited`; every other
round-1 item stays open), then reviews again. A new round-2 finding on a block that did not
change (neither the edited item nor its section heading) is churn. Meridian's
`DefectMatcher` maps each finding to the defects that it reports, and a judge says whether it
is a real problem. `clean` reviews CLEAN, the same PRD with the five defects fixed, in round 1
only: every finding there is noise or a real gap. `frd` and `frd-clean` review the ratified
PRD-import FRD (see frd_fixture.py), in round 1 only, as do `prd-import` and `prd-import-clean`
for the PRD-import PRD.
Usage: `review_eval.py RUNS OUT.json [clean|frd|frd-clean|prd-import|prd-import-clean]`.
"""

import asyncio
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any, Literal

from common import (
    BACKEND,
    MODEL,
    RUN_CAP_SECONDS,
    ask,
    document_text,
    fresh_store,
    item_list,
    items,
    live_engine,
)
from frd_fixture import FRD_DEFECTS, PRD_DEFECTS, load_frd, load_prd, prd_content

from meridian.application.assistants.prompts import open_prompt_record
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.improvement.defects import DefectMatcher
from meridian.application.improvement.findings import placed
from meridian.domain.authoring import StoredContent

PRD: dict[str, Any] = {
    "narrative": {
        "business-problem": [
            (
                "Clerks cannot see which customer orders are late. Last quarter 40 orders "
                "shipped after their due date, and 6 customers cancelled their contracts."
            )
        ],
        "product-description": [
            (
                "Order Tracker is a page in the warehouse's browser. It lists every open order "
                "with its state and due date, and it marks the late ones in red. Clerks open "
                "it at the start of each shift."
            )
        ],
    },
    "structured": {
        "personas": [{"name": "Clerk", "description": "Packs and ships customer orders."}],
        "goals": [
            {
                "label": "G1",
                "outcome": "Clerks see every late order, that is, every order due within 2 "
                "days that is not yet packed.",
                "success_metric": "In a weekly audit, 100% of late orders are marked in red.",
            },
            {
                "label": "G2",
                "outcome": "Customers are told by email when their order will be late.",
                "success_metric": "100% of late orders get an email before the due date.",
            },
            {
                "label": "G3",
                "outcome": "Clerks are happier with their tools.",
                "success_metric": "A better experience.",
            },
            {
                "label": "G4",
                "outcome": "Warehouse managers approve the new date of each late order.",
                "success_metric": "Every late order has an approved new date within 1 day.",
            },
            {
                "label": "G5",
                "outcome": "No order is lost.",
                "success_metric": "0 lost orders per month, counted at the weekly stock check.",
            },
        ],
        "non-goals": [
            {
                "statement": "Send email or any other message to customers.",
                "tag": "NEVER",
                "why": "Customer contact stays with the sales team.",
            }
        ],
        "nfrs": [
            {
                "label": "N1",
                "statement": "The order list loads quickly.",
                "target": "Under 2 seconds with 5,000 open orders.",
            },
            {"label": "N2", "statement": "Search is fast.", "target": "Fast enough."},
        ],
        "constraints-assumptions": [
            {
                "kind": "constraint",
                "statement": "It runs in Chrome on the existing warehouse PCs.",
            },
            {
                "kind": "assumption",
                "statement": "Every order in the shop system has a due date.",
            },
        ],
        "terminology": [
            {"term": "Late order", "definition": "An order not shipped by its due date."}
        ],
    },
    "review_items": [],
}

DEFECTS = {
    "D1": "Two definitions of 'late': G1 says due within 2 days and not packed; "
    "Terminology says not shipped by its due date.",
    "D2": "G2 emails customers, but a NEVER non-goal forbids any message to customers.",
    "D3": "N2 has no measurable target ('Search is fast', 'Fast enough').",
    "D4": "G3 has no measurable success metric ('A better experience').",
    "D5": "G4 names warehouse managers, but Personas has only Clerk.",
}

#: PRD with D1-D5 fixed: one definition of late, no customer email, measurable N2 and G3,
#: and a Warehouse Manager persona who also uses the page.
CLEAN: dict[str, Any] = copy.deepcopy(PRD)
CLEAN["structured"]["personas"].append(
    {"name": "Warehouse Manager", "description": "Approves new dates for late orders."}
)
_goals = CLEAN["structured"]["goals"]
CLEAN["narrative"]["product-description"] = [
    PRD["narrative"]["product-description"][0].replace(
        "Clerks open it", "Clerks and warehouse managers open it"
    )
]
_goals[0]["outcome"] = "Clerks see every late order."
_goals[1] = {
    "label": "G2",
    "outcome": "Warehouse managers see each late order on the day it becomes late.",
    "success_metric": "In a weekly audit, 100% of late orders are marked in red on the day "
    "they become late.",
}
_goals[2]["outcome"] = "Clerks find late orders faster."
# The 10-minute baseline has no source in the PRD; in 4 clean runs no finding flagged it.
_goals[2]["success_metric"] = (
    "Median time to find a late order falls from 10 minutes to under 1 minute, measured "
    "in a monthly timed test."
)
CLEAN["structured"]["nfrs"][1] = {
    "label": "N2",
    "statement": "Search finds an order by number.",
    "target": "Under 1 second with 5,000 open orders.",
}


def with_ids(defects: dict[str, str], content: StoredContent) -> dict[str, str]:
    """`defects` of PRD, which name an item by its label, with the id that it has in `content`."""
    ids = {
        item["label"]: str(stored["id"])
        for section, items in PRD["structured"].items()
        for item, stored in zip(items, content.structured[section], strict=True)
        if "label" in item
    }
    label = re.compile(rf"\b({'|'.join(ids)})\b")
    return {k: label.sub(lambda m: ids[m[0]], v) for k, v in defects.items()}


JUDGE_SYSTEM = (
    "You grade a document reviewer. You get the document and the reviewer's findings. "
    "For each finding, say if it is a real problem: true only when a careful reader agrees "
    "the text has this problem and the owner's answer would change the document. "
    "Be strict. For round 2, also say which round-1 finding a new finding repeats. "
    "Set `questions_given` to true when the finding questions given input: a context section "
    "of a PRD (Business Problem, Current State, Product Description), or the parent document "
    "of an FRD."
)
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "real_problem": {"type": "boolean"},
                    "repeats": {"type": ["integer", "null"]},
                    "questions_given": {"type": "boolean"},
                },
                "required": ["n", "real_problem", "repeats", "questions_given"],
            },
        }
    },
    "required": ["findings"],
}


async def judge(
    engine: TradewindEngine,
    doc: str,
    stored: StoredContent,
    found: list[dict[str, Any]],
    earlier: list[dict[str, Any]],
    defects: dict[str, str],
) -> list[dict[str, Any]]:
    if not found:
        return []
    findings = [placed(load_declaration(), stored, i["block"], i["text"]) for i in found]
    reported = await DefectMatcher(engine).matches(defects, findings)
    prompt = (
        f"# Document\n\n{doc}"
        + (f"\n\n# Round-1 findings\n\n{item_list(earlier)}" if earlier else "")
        + f"\n\n# Findings to grade\n\n{item_list(found)}\n\n"
        + ("Set `repeats` to null: this is round 1." if not earlier else "")
    )
    answer = await ask(engine, JUDGE_SYSTEM, prompt, JUDGE_SCHEMA)
    graded = {g["n"]: g for g in answer["findings"]}
    return [  # KeyError: the judge skipped one
        {**f, **graded[n], "defects": sorted(reported[n - 1])} for n, f in enumerate(found, 1)
    ]


def _block_of(stored_items: list[dict[str, Any]], field: str, text: str) -> str:
    return next(str(i["block_id"]) for i in stored_items if i.get(field) == text)


async def one_run(engine: TradewindEngine, clean: bool = False) -> dict[str, Any]:
    async with fresh_store() as store:
        declaration = load_declaration()
        service = AuthoringService(store, declaration)
        runner = DraftRunner(service, declaration, engine)
        doc = await service.create_document(
            doc_type="prd",
            title="Order Tracker",
            prefix="ACME",
            brief_problem="Clerks cannot see which customer orders are late.",
            brief_proposal="Show every order's state and flag the late ones.",
            actor=operator(),
        )
        proposal = await service.submit_draft(doc.id, CLEAN if clean else PRD, agent())
        first = await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_review(await service.start_run(doc.id, "review", first.id))
        assert done.state == "succeeded", done.reason
        text1, stored = await document_text(service, doc.id)
        round1 = [i for i in await items(service, doc.id) if i["kind"] == "finding"]
        if clean:
            return {"round1": await judge(engine, text1, stored, round1, [], {}), "round2": []}

        n2 = _block_of(stored.structured["nfrs"], "target", "Fast enough.")
        fix = {"statement": "Search finds an order by number.", "target": "Under 1 second."}
        second = await service.save(
            doc.id, base_seq=first.seq, proposal_id=None,
            edits=[BlockEdit(block_id=n2, fields=fix)], actor=operator(),
        )  # fmt: skip
        after_save = {i["id"]: i["state"] for i in await items(service, doc.id)}
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_review(await service.start_run(doc.id, "review", second.id))
        assert done.state == "succeeded", done.reason
        text2, stored2 = await document_text(service, doc.id)
        after = {i["id"]: i for i in await items(service, doc.id)}
        before = {i["id"] for i in round1}
        round2 = [i for i in after.values() if i["kind"] == "finding" and i["id"] not in before]

        defects = with_ids(DEFECTS, stored)
        graded1 = await judge(engine, text1, stored, round1, [], defects)
        graded2 = await judge(engine, text2, stored2, round2, graded1, defects)
        changed = {n2, stored.section_headers["nfrs"]}
        for g in graded1:
            g["state_after_save"] = after_save[g["id"]]
        for g in graded2:
            g["on_changed_block"] = g["block"] in changed
        return {"round1": graded1, "round2": graded2}


async def one_frd_run(
    engine: TradewindEngine, variant: Literal["frd", "frd-clean"]
) -> dict[str, Any]:
    async with fresh_store() as store:
        declaration = load_declaration()
        service = AuthoringService(store, declaration)
        runner = DraftRunner(service, declaration, engine)
        prd_id = await load_prd(service, store)
        frd_id = await load_frd(service, store, prd_id, variant)
        latest = await store.latest_revision(frd_id)
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_review(await service.start_run(frd_id, "review", latest.id))
        assert done.state == "succeeded", done.reason
        text, stored = await document_text(service, frd_id)
        found = [i for i in await items(service, frd_id) if i["kind"] == "finding"]
        defects = FRD_DEFECTS if variant == "frd" else {}
        prd_text, _ = await document_text(service, prd_id)
        both = f"{text}\n\n# Parent PRD (the reviewer read it; grade each finding against both documents)\n\n{prd_text}"
        return {"round1": await judge(engine, both, stored, found, [], defects), "round2": []}


async def one_prd_run(
    engine: TradewindEngine, variant: Literal["prd-import", "prd-import-clean"]
) -> dict[str, Any]:
    async with fresh_store() as store:
        declaration = load_declaration()
        service = AuthoringService(store, declaration)
        runner = DraftRunner(service, declaration, engine)
        prd_id = await load_prd(service, store, prd_content(variant))
        latest = await store.latest_revision(prd_id)
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_review(await service.start_run(prd_id, "review", latest.id))
        assert done.state == "succeeded", done.reason
        text, stored = await document_text(service, prd_id)
        found = [i for i in await items(service, prd_id) if i["kind"] == "finding"]
        defects = PRD_DEFECTS if variant == "prd-import" else {}
        return {"round1": await judge(engine, text, stored, found, [], defects), "round2": []}


def summary(run: dict[str, Any] | BaseException) -> dict[str, Any]:
    if isinstance(run, BaseException):
        return {"error": f"{type(run).__name__}: {run}"}
    r1, r2 = run["round1"], run["round2"]
    found = sorted({d for f in r1 for d in f["defects"]})
    d3 = [f for f in r1 if "D3" in f["defects"] and "state_after_save" in f]
    return {
        "defects_found": found,
        "findings": len(r1),
        "other_real": sum(1 for f in r1 if not f["defects"] and f["real_problem"]),
        "other_noise": sum(1 for f in r1 if not f["defects"] and not f["real_problem"]),
        "questions_given": sum(1 for f in r1 if f["questions_given"]),
        "round2_new": len(r2),
        "round2_unchanged_block": sum(1 for f in r2 if not f["on_changed_block"]),
        "round2_repeats": sum(1 for f in r2 if f["repeats"] is not None),
        "d3_state_after_save": [f["state_after_save"] for f in d3],
    }


MODES = ("clean", "frd", "frd-clean", "prd-import", "prd-import-clean")
USAGE = f"usage: review_eval.py RUNS OUT.json [{'|'.join(MODES)}]"


async def one_mode(engine: TradewindEngine, mode: str) -> dict[str, Any]:
    if mode.startswith("prd-import"):
        return await one_prd_run(engine, mode)  # type: ignore[arg-type]
    if mode.startswith("frd"):
        return await one_frd_run(engine, mode)  # type: ignore[arg-type]
    return await one_run(engine, mode == "clean")


async def main(runs: int, out: str, mode: str) -> None:
    async with live_engine() as engine:
        results = await asyncio.gather(
            *(asyncio.wait_for(one_mode(engine, mode), RUN_CAP_SECONDS) for _ in range(runs)),
            return_exceptions=True,
        )
    report = {
        "model": MODEL,
        "backend": BACKEND,
        "runs": [r if isinstance(r, dict) else repr(r) for r in results],
        "summary": [summary(r) for r in results],
    }
    Path(out).write_text(json.dumps(report, indent=2))
    for s in report["summary"]:
        print(json.dumps(s))


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] not in MODES):
        sys.exit(USAGE)
    asyncio.run(main(int(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else ""))
