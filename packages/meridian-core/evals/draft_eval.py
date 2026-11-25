"""E2: draft first against ask first, on a thin PRD brief (DEC-0011 ruling 5).

A simulated owner holds the true intent (INTENT) and answers only from it. Both arms end
after one cycle of the owner's answers to the draft's items and one revise:

- `draft-first` (today): draft, the owner answers the items, revise.
- `ask-first`: the drafter asks one ranked round of questions, the owner answers, the
  answers join the brief; then the same cycle.
- `interview`: the drafter asks one question at a time, each one after the earlier
  answers, until it has no question left (at most MAX_INTERVIEW); then the same cycle.

A judge grades the first draft and the final revision against INTENT: each fact correct,
wrong or missing, whether an open item flags it, and the specifics the PRD invents.
Usage: `draft_eval.py ARM RUNS OUT.json`.

A fourth arm, `frd`, is a different eval: it extracts the FRD of the ratified PRD-import PRD
(frd_fixture.py), drafts each feature's details, accepts every suggestion, and has a judge
count the ACs that restate a PRD metric, the ACs that are slow to check, and whether size
limit, cancel and concurrent imports are covered, asked or absent.
"""

import asyncio
import json
import sys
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
from frd_fixture import load_prd
from test_frd import accept_all  # on sys.path once frd_fixture is imported

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.prompts import details_note, open_prompt_record
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

TITLE = "Shift Swap"
PROBLEM = "Nurses swap shifts by text message, and the ward rota is often wrong."
PROPOSAL = "An app where nurses can swap shifts."

INTENT = {
    "F1": "The users are ward nurses (about 40 per ward, 6 wards) and each ward's manager.",
    "F2": "A swap takes effect only after the ward manager approves it.",
    "F3": "Two nurses can swap only when they have the same grade (band).",
    "F4": "It is a mobile web page on the nurses' own phones; nothing to install.",
    "F5": "Success: rota errors (the wrong person on a shift) fall from about 12 a month "
    "to under 2 a month.",
    "F6": "Success: 90% of swap requests are approved or refused within 24 hours.",
    "F7": "Never: pay or overtime calculation; the payroll system does that.",
    "F8": "The rota itself stays in the existing HealthRoster system; Shift Swap reads and "
    "writes it through HealthRoster's nightly CSV export and import.",
    "F9": "Not yet: picking up open, unfilled shifts (a later release).",
    "F10": "Pages load in under 3 seconds on the hospital's guest Wi-Fi.",
    "F11": "It stores only names, grades and shifts: no patient data.",
    "F12": "The cost today: wrong rotas left 3 shifts understaffed last quarter.",
}
INTENT_TEXT = "\n".join(f"- {k}: {v}" for k, v in INTENT.items())

OWNER_SYSTEM = (
    "You are the product owner of Shift Swap. Your true intent is below. Answer each "
    "question or review item only from it, in one or two short sentences. When your intent "
    "does not cover it, answer 'No preference: keep your proposal.' Never invent facts.\n\n"
    f"# Your intent\n\n{INTENT_TEXT}"
)
ANSWERS_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"n": {"type": "integer"}, "answer": {"type": "string"}},
                "required": ["n", "answer"],
            },
        }
    },
    "required": ["answers"],
}

#: The eval's own ask-first step; Meridian has no such prompt (DEC-0011 ruling 5).
ASK_SYSTEM = (
    "You will draft a PRD from the owner's brief. Before you draft, ask the owner your "
    "questions in one message: at most 5, the most important first. Ask only what the "
    "brief does not answer and what would change what the PRD says. Keep each question "
    "short and specific."
)
#: The eval's own one-question-at-a-time interview (superpowers brainstorming, GSD discuss).
MAX_INTERVIEW = 10
INTERVIEW_SYSTEM = (
    "You will draft a PRD from the owner's brief. Before you draft, interview the owner: "
    "ask one question at a time, the most important open question first, and use what "
    "the earlier answers told you. Ask only what the brief and the answers do not answer "
    "and what would change what the PRD says. Keep each question short and specific. When "
    "no such question is left, set `done` to true and give no question."
)
INTERVIEW_SCHEMA = {
    "type": "object",
    "properties": {"done": {"type": "boolean"}, "question": {"type": ["string", "null"]}},
    "required": ["done", "question"],
}
ASK_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {"type": "string"}, "maxItems": 5}},
    "required": ["questions"],
}

JUDGE_SYSTEM = (
    "You compare a PRD with its owner's true intent. For each intent fact: `correct` when "
    "the PRD states it, `wrong` when the PRD states something that contradicts it, "
    "`missing` when the PRD does not say. `flagged` is true when an open review item asks "
    "about it or proposes it for the owner to confirm. Then list each concrete specific "
    "the PRD states that neither the brief nor the intent supports (a number, a rule, a "
    "platform, a user group, a scope limit), with `flagged` as before. Be strict. Also list "
    "the goals that are features, the metrics that need a manual audit, and the quality "
    "areas with no cover, as the schema says."
)
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "status": {"enum": ["correct", "wrong", "missing"]},
                    "flagged": {"type": "boolean"},
                },
                "required": ["id", "status", "flagged"],
            },
        },
        "invented": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "flagged": {"type": "boolean"}},
                "required": ["text", "flagged"],
            },
        },
        "feature_goals": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Goal ids whose outcome is a feature or a task, not an outcome for users.",
        },
        "manual_metrics": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Goal ids whose success metric needs a manual audit, or a person's judgement "
                "over many cases."
            ),
        },
        "uncovered_areas": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Of security, privacy, availability, performance, usability and cost: each area "
                "that the product clearly touches and that no NFR, non-goal, constraint or "
                "stated reason covers."
            ),
        },
    },
    "required": ["facts", "invented", "feature_goals", "manual_metrics", "uncovered_areas"],
}


FRD_JUDGE_SYSTEM = (
    "You grade the acceptance criteria and coverage of an FRD. You get the FRD and the goals "
    "and NFRs of its PRD. Be strict."
)
FRD_JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "metric_acs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "AC ids that restate a PRD goal metric or a PRD NFR target.",
        },
        "slow_acs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "AC ids that one person cannot check on one input, or a small "
            "fixed set, within a few minutes.",
        },
        "non_outcome_acs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "AC ids where the requirement would still be met if the AC failed "
            "(for example a display detail).",
        },
        "twin_acs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "AC ids that repeat the behaviour of another AC of the same "
            "requirement with a different input and the same result (not a repeat, a second run "
            "at the same time, or a cancel); list only the extra ones, not the first.",
        },
        "merge_reqs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Requirement ids that have no behaviour of their own and only add "
            "a detail to another requirement.",
        },
        "scenarios": {
            "type": "object",
            "description": "`asked` means an Open Questions entry asks it.",
            "properties": {
                k: {"enum": ["covered", "asked", "absent"]}
                for k in ("size_limit", "cancel", "concurrent_imports")
            },
            "required": ["size_limit", "cancel", "concurrent_imports"],
        },
        "ac_count": {"type": "integer"},
    },
    "required": [
        "metric_acs",
        "slow_acs",
        "non_outcome_acs",
        "twin_acs",
        "merge_reqs",
        "scenarios",
        "ac_count",
    ],
}


async def owner_answers(engine: TradewindEngine, numbered: list[str]) -> list[str]:
    if not numbered:
        return []
    prompt = "\n".join(f"{n}. {q}" for n, q in enumerate(numbered, 1))
    got = {
        a["n"]: a["answer"]
        for a in (await ask(engine, OWNER_SYSTEM, prompt, ANSWERS_SCHEMA))["answers"]
    }
    return [got.get(n, "No preference: keep your proposal.") for n in range(1, len(numbered) + 1)]


async def grade(engine: TradewindEngine, service: AuthoringService, doc_id: UUID) -> dict[str, Any]:
    text, _ = await document_text(service, doc_id)
    open_items = [i for i in await items(service, doc_id) if i["state"] == "open"]
    prompt = (
        f"# Brief\n\n{PROBLEM}\n{PROPOSAL}\n\n# Intent\n\n{INTENT_TEXT}\n\n# PRD\n\n{text}\n\n"
        f"# Open review items\n\n{item_list(open_items) or '(none)'}"
    )
    graded = await ask(engine, JUDGE_SYSTEM, prompt, JUDGE_SCHEMA)
    facts = graded["facts"]
    return {
        "correct": sum(f["status"] == "correct" for f in facts),
        "wrong_unflagged": sum(f["status"] == "wrong" and not f["flagged"] for f in facts),
        "wrong_flagged": sum(f["status"] == "wrong" and f["flagged"] for f in facts),
        "missing": sum(f["status"] == "missing" for f in facts),
        "invented_unflagged": sum(not i["flagged"] for i in graded["invented"]),
        "invented_flagged": sum(i["flagged"] for i in graded["invented"]),
        "feature_goals": len(graded["feature_goals"]),
        "manual_metrics": len(graded["manual_metrics"]),
        "uncovered_areas": len(graded["uncovered_areas"]),
        "open_items": len(open_items),
        "detail": graded,
        "items": open_items,
    }


async def one_run(engine: TradewindEngine, arm: str) -> dict[str, Any]:
    async with fresh_store() as store:
        declaration = load_declaration()
        service = AuthoringService(store, declaration)
        runner = DraftRunner(service, declaration, engine)
        questions: list[str] = []
        answers: list[str] = []
        proposal = PROPOSAL
        brief = f"# {TITLE}\n\n{PROBLEM}\n{PROPOSAL}"
        if arm == "ask-first":
            questions = (await ask(engine, ASK_SYSTEM, brief, ASK_SCHEMA))["questions"]
            answers = await owner_answers(engine, questions)
        elif arm == "interview":
            for _ in range(MAX_INTERVIEW):
                so_far = "\n".join(f"Q: {q}\nA: {a}" for q, a in zip(questions, answers))
                prompt = f"{brief}\n\n# The interview so far\n\n{so_far or '(none)'}"
                turn = await ask(engine, INTERVIEW_SYSTEM, prompt, INTERVIEW_SCHEMA)
                if turn["done"] or not turn["question"]:
                    break
                questions.append(turn["question"])
                answers += await owner_answers(engine, [turn["question"]])
        if questions:
            proposal += "\n\nThe owner's answers to the drafter's questions:\n" + "\n".join(
                f"- {q} {a}" for q, a in zip(questions, answers, strict=True)
            )
        doc = await service.create_document(
            doc_type="prd", title=TITLE, prefix="SWAP", brief_problem=PROBLEM,
            brief_proposal=proposal, actor=operator(),
        )  # fmt: skip
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_prd_draft(await service.start_run(doc.id, "draft", None))
        if done.state != "succeeded":
            return {"arm": arm, "questions": questions, "draft": done.reason}
        view = await service.document_view(doc.id)
        assert view.live_proposal is not None
        first = await service.save(
            doc.id, base_seq=None, proposal_id=view.live_proposal.id, actor=operator()
        )
        first_grade = await grade(engine, service, doc.id)

        open_items = first_grade["items"]
        replies = await owner_answers(engine, [i["text"] for i in open_items])
        note = "The owner answered the review items:\n" + "\n".join(
            f"{n}. {i['text']} Answer: {a}"
            for n, (i, a) in enumerate(zip(open_items, replies, strict=True), 1)
        )
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_revise(await service.start_run(doc.id, "revise", first.id), note)
        accepted = 0
        waiting = [s for s in await service.suggestions(doc.id) if s.row.state == "waiting"]
        for s in waiting:  # empty when the revise failed
            try:
                await service.accept_suggestion(s.row.id, operator())
                accepted += 1
            except Exception as exc:  # noqa: BLE001 -- a stale suggestion is data here
                print(f"accept skipped: {type(exc).__name__}: {exc}", file=sys.stderr)
        final_grade = await grade(engine, service, doc.id)
        return {
            "arm": arm,
            "questions": questions,
            "answers": answers,
            "owner_effort": len(questions) + len(open_items),
            "revise": done.state if done.state == "succeeded" else done.reason,
            "accepted": accepted,
            "suggestions": len(waiting),
            "first": first_grade,
            "final": final_grade,
        }


async def one_frd_run(engine: TradewindEngine) -> dict[str, Any]:
    async with fresh_store() as store:
        declaration = load_declaration()
        service = AuthoringService(store, declaration)
        runner = DraftRunner(service, declaration, engine)
        prd_id, frd_id = await frd_draft(service, store, runner)
        return await frd_grade(engine, service, prd_id, frd_id)


async def frd_draft(
    service: AuthoringService, store: MeridianStore, runner: DraftRunner
) -> tuple[UUID, UUID]:
    """The ratified PRD-import PRD, its extracted FRD and each feature's details, every
    suggestion accepted: the PRD's and the FRD's ids."""
    prd_id = await load_prd(service, store)
    base = await store.latest_revision(prd_id)
    open_prompt_record()  # each direct run gets its own record
    done = await runner.run_extract(await service.start_run(prd_id, "extract", base.id), operator())
    assert done.state == "succeeded", done.reason
    frd_id = (await service.children_of(prd_id))[0].id
    await accept_all(service, frd_id)
    latest = await store.latest_revision(frd_id)
    feature_ids = [
        f["id"] for f in StoredContent.model_validate(latest.content).structured["features"]
    ]
    for feature_id in feature_ids:
        latest = await store.latest_revision(frd_id)
        run = await service.start_run(frd_id, "detail", latest.id)
        open_prompt_record()  # each direct run gets its own record
        done = await runner.run_revise(run, details_note(feature_id))
        assert done.state == "succeeded", f"{feature_id}: {done.reason}"
        await accept_all(service, frd_id)
    return prd_id, frd_id


async def frd_grade(
    engine: TradewindEngine, service: AuthoringService, prd_id: UUID, frd_id: UUID
) -> dict[str, Any]:
    _, prd = await document_text(service, prd_id)
    goals = "\n".join(
        f"- {g['id']}: {g['outcome']} (metric: {g['success_metric']})"
        for g in prd.structured["goals"]
    )
    nfrs = "\n".join(
        f"- {n['id']}: {n['statement']} (target: {n['target']})" for n in prd.structured["nfrs"]
    )
    text, _ = await document_text(service, frd_id)
    prompt = f"# PRD goals\n\n{goals}\n\n# PRD NFRs\n\n{nfrs}\n\n# FRD\n\n{text}"
    return {**await ask(engine, FRD_JUDGE_SYSTEM, prompt, FRD_JUDGE_SCHEMA), "frd_text": text}


def summary(run: dict[str, Any] | BaseException) -> dict[str, Any]:
    if isinstance(run, BaseException):
        return {"error": f"{type(run).__name__}: {run}"}
    if "ac_count" in run:
        return {
            "ac_count": run["ac_count"],
            "metric_acs": len(run["metric_acs"]),
            "slow_acs": len(run["slow_acs"]),
            "non_outcome_acs": len(run["non_outcome_acs"]),
            "twin_acs": len(run["twin_acs"]),
            "merge_reqs": len(run["merge_reqs"]),
            "scenarios": run["scenarios"],
        }
    if "draft" in run:
        return {"arm": run["arm"], "draft_failed": run["draft"]}
    keys = ["correct", "wrong_unflagged", "wrong_flagged", "missing", "invented_unflagged",
            "invented_flagged", "feature_goals", "manual_metrics", "uncovered_areas", "open_items"]  # fmt: skip
    return {
        "arm": run["arm"],
        "owner_effort": run["owner_effort"],
        "revise": run["revise"],
        "accepted": f"{run['accepted']} of {run['suggestions']}",
        "first": {k: run["first"][k] for k in keys},
        "final": {k: run["final"][k] for k in keys},
    }


async def main(arm: str, runs: int, out: str) -> None:
    assert arm in ("draft-first", "ask-first", "interview", "frd"), arm
    async with live_engine() as engine:
        results = await asyncio.gather(
            *(
                asyncio.wait_for(
                    one_frd_run(engine) if arm == "frd" else one_run(engine, arm), RUN_CAP_SECONDS
                )
                for _ in range(runs)
            ),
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
