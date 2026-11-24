"""E3: drive a PRD or an FRD to an open Ratify gate with a simulated owner, and count the cost.

Each round is the owner's real path on the web page: request a review when none is open, run
it, read the gate; ratify when it is open. Else a simulated owner, who holds the intent,
decides each open item: `answer` (a reply and the answer run, its suggestion accepted) or
`reject` (with a reason; a reopened item is overruled, the only way left to hold a reason).
At most MAX_ROUNDS owner rounds, then one more review and gate (`final_review`). A judge then
grades the final document. A run that passes RUN_CAP_SECONDS reports its record so far,
with `timed_out` true and no judge.

- `prd`: draft_eval's thin Shift Swap brief, drafted and saved; the intent is draft_eval's INTENT.
- `frd`: the FRD of the ratified PRD-import PRD, extracted and detailed as draft_eval's `frd`
  arm does; the intent is the PRD and the ratified FRD (`frd-clean`).

Usage: `drive_eval.py prd|frd RUNS OUT.json`.
"""

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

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
from draft_eval import INTENT_TEXT, PROBLEM, PROPOSAL, TITLE, frd_draft, frd_grade, grade
from frd_fixture import FIXTURE, frd_content
from test_frd import accept_all  # on sys.path once frd_fixture is imported

from meridian.application.assistants.prompts import answer_note
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.render import render_markdown
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

MAX_ROUNDS = 6

OWNER_SYSTEM = (
    "You are the owner of the document below. Your true intent is below. For each numbered "
    "review item, give one decision. `answer`: answer it only from your intent, in one or two "
    "short sentences; when your intent does not cover it, answer 'No preference: keep your "
    "proposal.' Never invent facts. `reject`: Reject an item only when the intent rules it "
    "out or it is not a real problem; give the reason in one sentence.\n\n"
    "# Your intent\n\n{intent}"
)
DECISIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "action": {"enum": ["answer", "reject"]},
                    "text": {"type": "string"},
                },
                "required": ["n", "action", "text"],
            },
        }
    },
    "required": ["decisions"],
}


def decided(
    open_items: list[dict[str, Any]], decisions: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], str, str]]:
    """Each open item with the owner's action and text; `KeyError` when an item has no
    decision, `ValueError` for a repeated `n`, an unknown action or a blank text."""
    by_n = {d["n"]: d for d in decisions}
    if len(by_n) != len(decisions):
        raise ValueError(f"a repeated n in {[d['n'] for d in decisions]}")
    out = []
    for n, item in enumerate(open_items, 1):
        d = by_n[n]
        if d["action"] not in ("answer", "reject") or not d["text"].strip():
            raise ValueError(f"decision {n}: {d}")
        out.append((item, d["action"], d["text"]))
    return out


def new_record(mode: str) -> dict[str, Any]:
    """A run's record, filled as the run goes, so a run that hits the cap still reports."""
    return {
        "mode": mode, "timed_out": False, "ratified": False, "final_review": False,
        "review_rounds": 0, "answers": 0, "rejects": 0, "answer_runs_failed": 0,
        "agent_runs": 0, "wall_seconds": None, "final_reasons": [], "final": None,
    }  # fmt: skip


async def capped(engine: TradewindEngine, mode: str) -> dict[str, Any]:
    record = new_record(mode)
    try:
        await asyncio.wait_for(one_run(engine, record), RUN_CAP_SECONDS)
    except TimeoutError:
        # A timeout in the judge keeps the drive's own time; one in the drive takes the cap.
        record |= {
            "timed_out": True,
            "wall_seconds": record.get("wall_seconds") or RUN_CAP_SECONDS,
            "final": None,
        }
    return record


async def one_run(engine: TradewindEngine, record: dict[str, Any]) -> None:
    mode = record["mode"]
    async with fresh_store() as store:
        started = time.monotonic()
        declaration = load_declaration()
        service = AuthoringService(store, declaration)
        runner = DraftRunner(service, declaration, engine)
        if mode == "prd":
            intent = INTENT_TEXT
            doc = await service.create_document(
                doc_type="prd", title=TITLE, prefix="SWAP", brief_problem=PROBLEM,
                brief_proposal=PROPOSAL, actor=operator(),
            )  # fmt: skip
            done = await runner.run_prd_draft(await service.start_run(doc.id, "draft", None))
            assert done.state == "succeeded", done.reason
            view = await service.document_view(doc.id)
            assert view.live_proposal is not None
            await service.save(
                doc.id, base_seq=None, proposal_id=view.live_proposal.id, actor=operator()
            )
            prd_id, doc_id = None, doc.id
        else:
            prd_id, doc_id = await frd_draft(service, store, runner)
            prd_text, _ = await document_text(service, prd_id)
            frd = StoredContent.model_validate(frd_content("frd-clean"))
            frd_text = render_markdown(declaration, FIXTURE["frd"]["title"], frd)
            intent = (
                f"{prd_text}\n\nThe owner's decisions are the ones in this ratified FRD.\n\n"
                f"{frd_text}"
            )
        owner = OWNER_SYSTEM.format(intent=intent)
        for n in range(MAX_ROUNDS + 1):  # the last pass only reviews, so last-round answers count
            final_review = record["final_review"] = n == MAX_ROUNDS
            record["review_rounds"] += not final_review
            if all(r.completed_at is not None for r in await service.review_requests(doc_id)):
                await service.request_review(doc_id, operator())
            latest = await store.latest_revision(doc_id)
            done = await runner.run_review(await service.start_run(doc_id, "review", latest.id))
            if done.state != "succeeded":
                print(f"review failed: {done.reason}", file=sys.stderr)
            gate = await service.gate(doc_id)
            record["agent_runs"] = len(await service.runs_for(doc_id))
            record["final_reasons"] = [] if gate.can_ratify else list(gate.reasons)
            if gate.can_ratify:
                await service.ratify(doc_id, revision_seq=gate.revision_seq, actor=operator())
                record["ratified"] = True
                break
            if final_review:
                break
            open_items = [i for i in await items(service, doc_id) if i["state"] == "open"]
            if not open_items:
                continue
            text, _ = await document_text(service, doc_id)
            prompt = f"# Document\n\n{text}\n\n# Open review items\n\n{item_list(open_items)}"
            got = await ask(engine, owner, prompt, DECISIONS_SCHEMA)
            for item, action, reply in decided(open_items, got["decisions"]):
                item_id = UUID(item["id"])
                if action == "reject":
                    record["rejects"] += 1
                    if (await service.thread(item_id)).reopened_at is not None:
                        await service.overrule_item(item_id, reply, operator())
                    else:
                        await service.reject_item(item_id, reply, operator())
                    continue
                record["answers"] += 1
                await service.reply(item_id, reply, operator())
                latest = await store.latest_revision(doc_id)
                run = await service.start_run(doc_id, "revise", latest.id)
                try:
                    done = await runner.run_revise(run, answer_note(str(item_id)))
                    assert done.state == "succeeded", done.reason
                    await accept_all(service, doc_id)
                except Exception as exc:  # noqa: BLE001 -- a failed answer run is data here
                    record["answer_runs_failed"] += 1
                    print(f"answer failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                    for s in await service.suggestions(doc_id):
                        if s.row.state == "waiting":  # the owner turns down what it cannot take
                            await service.reject_suggestion(
                                s.row.id, "It cannot be accepted.", operator()
                            )
        record["agent_runs"] = len(await service.runs_for(doc_id))
        record["wall_seconds"] = round(time.monotonic() - started)  # the drive only, not the judge
        record["final"] = (
            await grade(engine, service, doc_id)
            if prd_id is None
            else await frd_grade(engine, service, prd_id, doc_id)
        )


def summary(run: dict[str, Any] | BaseException) -> dict[str, Any]:
    if isinstance(run, BaseException):
        return {"error": f"{type(run).__name__}: {run}"}
    final = run["final"]
    judged = (
        None
        if final is None
        else (
            {
                k: len(final[k])
                for k in ("metric_acs", "slow_acs", "non_outcome_acs", "twin_acs", "merge_reqs")
            }
            | {"ac_count": final["ac_count"], "scenarios": final["scenarios"]}
            if run["mode"] == "frd"
            else {k: v for k, v in final.items() if k not in ("detail", "items")}
        )
    )
    keys = ["timed_out", "ratified", "final_review", "review_rounds", "answers", "rejects",
            "answer_runs_failed", "agent_runs", "wall_seconds", "final_reasons"]  # fmt: skip
    return {**{k: run[k] for k in keys}, "final": judged}


async def main(mode: str, runs: int, out: str) -> None:
    assert mode in ("prd", "frd"), mode
    async with live_engine() as engine:
        results = await asyncio.gather(
            *(capped(engine, mode) for _ in range(runs)),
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
    asyncio.run(main(sys.argv[1], int(sys.argv[2]), sys.argv[3]))
