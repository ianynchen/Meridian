"""The surprising examples of a review of an FRD with a real agent (MERIDIAN-295).

A gym books classes. One of three requirements has a rule that is clear and can surprise: a
cancellation less than 2 hours before the class costs one credit. The text says the result for a
member who books 30 minutes before the class and cancels one minute later, and no criterion does.
The FRD gives no hint. The other two requirements are dull.

One real review of the FRD (the review session and the examples session), then "Correct" on the
example of the rule. The model is the one of the reviewer in `docs/meridian.example.toml`. A test
cannot say if an example surprises: a person reads the examples, which `-s` prints.
"""

import asyncio
import os

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.examples import EXAMPLE_CLASS, Example
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.identity import engine as system

#: A review session, then the examples session.
TIME_CAP = 900
RULE = "REQ-GYM-002"
REQUIREMENTS = (  # statement, then one criterion that does not decide the edge
    ("The system shows each class of the next seven days with its start time and its room.",
     ("a class tomorrow at 18:00 in room 2", "a member opens the list of classes",
      "the list shows the class with 18:00 and room 2")),
    (("A member who cancels a class booking less than 2 hours before the class starts loses one"
      " credit."),
     ("a booking made on Monday for a class on Friday at 18:00",
      "the member cancels on Friday at 17:00", "the member loses one credit")),
    ("A member signs in with an email address and a password.",
     ("a member with an account", "the member gives the right email address and password",
      "the system shows the classes")),
)  # fmt: skip


@pytest.fixture
def live_model() -> str:
    return os.environ.get("MERIDIAN_LIVE_MODEL", "claude-opus-5-5")


def insert(section: str, item: dict[str, object]) -> dict[str, object]:
    return {"section": section, "action": "insert", "block_id": None, "after": None, "item": item}


async def reviewed(service: AuthoringService, doc_id) -> None:
    for request in await service.review_requests(doc_id):
        if request.completed_at is None:
            await service.complete_review(doc_id, request.id, actor=system())


async def frd_of_the_gym(service: AuthoringService, store: MeridianStore):
    """The FRD with `REQUIREMENTS`, below a ratified PRD. No agent writes either of them."""
    prd = await service.create_document(
        doc_type="prd",
        title="Gym classes",
        prefix="GYM",
        brief_problem="Members cannot book a class without a phone call.",
        brief_proposal="Let members book and cancel classes online.",
        actor=operator(),
    )
    draft = await service.submit_draft(
        prd.id,
        {
            "narrative": {
                "business-problem": ["Members cannot book a class without a phone call."],
                "product-description": [
                    (
                        "Members book and cancel the classes of the gym online. A booking uses"
                        " credits that the member buys."
                    )
                ],
            },
            "structured": {
                "personas": [{"name": "Member", "description": "Takes classes at the gym."}],
                "goals": [
                    {
                        "label": "G1",
                        "outcome": "Members book classes without a call",
                        "success_metric": "90% of bookings are online",
                    }
                ],
            },
            "review_items": [],
        },
        agent(),
    )
    await service.save(prd.id, base_seq=None, proposal_id=draft.id, actor=operator())
    await reviewed(service, prd.id)
    await service.ratify(prd.id, revision_seq=1, actor=operator())

    base = await store.latest_revision(prd.id)
    assert base is not None
    [goal] = base.content["structured"]["goals"]
    feature = insert(
        "features",
        {
            "label": "F1",
            "name": "Class booking",
            "summary": "Members sign in, see the classes, book and cancel.",
            "goals": [goal["id"]],
            "derived_from": [goal["block_id"]],
        },
    )
    run = await service.start_run(prd.id, "extract", base.id)
    frd = await service.submit_extraction(
        prd.id, [("Per G1.", [feature])], [], agent(),
        operator=operator(), run_id=run.id, attempts=1, usage=None,
    )  # fmt: skip

    async def accept_all() -> None:
        for view in await service.suggestions(frd.id):
            if view.row.state == "waiting":
                await service.accept_suggestion(view.row.id, operator())

    await accept_all()
    base = await store.latest_revision(frd.id)
    assert base is not None
    [name] = base.content["structured"]["features"]
    run = await service.start_run(frd.id, "detail", base.id)
    changes = []
    for n, (statement, (given, when, then)) in enumerate(REQUIREMENTS, 1):
        requirement = {"label": f"R{n}", "statement": statement, "feature": name["id"]}
        criterion = {"shape": "behavioural", "given": given, "when": when, "then": then}
        changes.append(insert("functional-requirements", requirement))
        changes.append(
            insert("acceptance-criteria", {"requirement": f"R{n}", "criterion": criterion})
        )
    await service.submit_suggestions(
        frd.id, [("Details.", changes)], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all()
    return frd.id


async def test_a_real_agent_shows_the_surprise_of_a_clear_rule_and_correct_stores_it(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(TIME_CAP):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        frd = await frd_of_the_gym(service, live_store)
        await service.request_review(frd, operator())
        runner = DraftRunner(
            service, declaration, engine, settings=RunnerSettings(examples_pass=True)
        )
        chains = RunCoordinator(runner)
        run = await chains.start_review(frd)
        await chains.wait_idle()
        run = await service.get_run(run.id)

        threads = await service.threads(frd)
        found = [(t, e) for t in threads if (e := Example.of(t)) is not None]
        print(f"== usage\n{(run.usage or {}).get('examples')}")
        for _, e in found:
            print(f"== example on {e.requirement}")
            for part in ("quote", "given", "when", "then", "why", "proposal"):
                print(f"{part}: {getattr(e, part)}")
        for t in threads:
            if t.class_ != EXAMPLE_CLASS:
                print(f"== review item: {t.kind} {t.class_} {t.severity}")

        assert run.state == "succeeded", run.reason
        assert (run.usage or {})["examples"]["state"] == "ok"  # type: ignore[index]
        on_rule = [t for t, e in found if e.requirement == RULE]
        assert on_rule, "no example on the rule"
        row = await service.confirm_example(on_rule[0].id, operator())
        added = row.content["structured"]["acceptance-criteria"][-1]
        assert added["requirement"] == RULE
        assert (await service.thread(on_rule[0].id)).state == "accepted"
