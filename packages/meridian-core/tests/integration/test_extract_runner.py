"""The extract and draft-details runs against the real scratch store, with the scripted fake
engine (journey §6; DEC-0021): extraction creates the FRD through the repair loop, and
draft details is a revise run whose prompt reads the ratified PRD."""

from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, prompts_used
from test_frd import G1, G2, accept_all, change, feature, latest, prd
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineCapabilities
from meridian.application.assistants.prompts import ste_system
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import DocumentRow


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def runner(service: AuthoringService, fake: FakeEngine) -> DraftRunner:
    return DraftRunner(service, load_declaration(), fake)


async def features(store: MeridianStore, prd_id: UUID, goals: tuple[str, ...]) -> dict[str, Any]:
    return {
        "suggestions": [
            {"reason": f"Per {g}.", "changes": [await feature(store, prd_id, n, g)]}
            for n, g in enumerate(goals, 1)
        ],
        "review_items": [],
    }


async def extracted(service: AuthoringService, store: MeridianStore) -> tuple[UUID, DocumentRow]:
    """A ratified PRD and its FRD, made by an extract run, with every feature accepted."""
    prd_id = await prd(service)
    extracts = runner(service, FakeEngine([turn(await features(store, prd_id, (G1, G2)))]))
    await extracts.start_extract(prd_id, operator())
    await extracts.wait_idle()
    [frd] = await store.children_of(prd_id)
    assert frd is not None
    await accept_all(service, frd.id)
    return prd_id, frd


async def test_extract_creates_the_frd(service: AuthoringService, meridian_store: MeridianStore):
    prd_id = await prd(service)
    fake = FakeEngine([turn(await features(meridian_store, prd_id, (G1, G2)), {"x": 2})])
    extracts = runner(service, fake)

    run = await extracts.start_extract(prd_id, operator())
    await extracts.wait_idle()

    done = await service.get_run(run.id)
    assert (done.document_id, done.verb, done.state, done.attempts) == (
        prd_id, "extract", "succeeded", 1
    )  # fmt: skip
    assert {"ste.md", "extract-system.md", "extract.md"} <= await prompts_used(service, run.id)
    base = await meridian_store.latest_revision(prd_id)
    assert base is not None and done.base_revision_id == base.id
    [frd] = await meridian_store.children_of(prd_id)
    assert frd is not None and frd.created_by == operator().as_str()
    assert [v.row.reason for v in await service.suggestions(frd.id)] == [f"Per {G1}.", f"Per {G2}."]
    ((_, system, schema, session),) = fake.sessions
    assert system.removeprefix(ste_system() + "\n\n").startswith(
        "You are writing a Feature Requirements Document."
    )
    assert "You propose features. The owner decides." in system
    assert "suggestions" in schema["properties"]
    (prompt,) = session.prompts
    assert G1 in prompt and "Orders ship on time" in prompt and "<!-- mdid:" in prompt


async def test_an_unclaimed_goal_goes_back_to_the_agent(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    fake = FakeEngine(
        [
            turn(await features(meridian_store, prd_id, (G1,))),
            turn(await features(meridian_store, prd_id, (G1, G2))),
        ]
    )
    extracts = runner(service, fake)

    run = await extracts.start_extract(prd_id, operator())
    await extracts.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert f"no features.goals names {G2}" in repair
    assert await meridian_store.children_of(prd_id) != []


async def test_extract_needs_a_ratified_prd_and_no_frd(
    service: AuthoringService, meridian_store: MeridianStore
):
    unratified = await prd(service, ratify=False)
    extracts = runner(service, FakeEngine([]))
    with pytest.raises(ValueError, match="^Extract needs the PRD's latest revision ratified$"):
        await extracts.start_extract(unratified, operator())
    prd_id, _ = await extracted(service, meridian_store)
    with pytest.raises(ValueError, match="^This PRD already has an FRD$"):
        await extracts.start_extract(prd_id, operator())
    assert [r.verb for r in await service.runs_for(prd_id)] == ["extract"]


async def test_draft_details_reads_the_prd(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd = await extracted(service, meridian_store)
    output = {
        "suggestions": [
            {
                "reason": "Details of FEAT-ACME-01.",
                "changes": [
                    change("functional-requirements",
                           {"label": "R1", "statement": "It tracks.", "feature": "FEAT-ACME-01"}),
                    change("acceptance-criteria",
                           {"label": "A1", "requirement": "R1",
                            "criterion": {"shape": "invariant", "always": "tracked"}}),
                ],
            }
        ],
        "review_items": [],
    }  # fmt: skip
    fake = FakeEngine([turn(output)])
    details = runner(service, fake)

    run = await details.start_details(frd.id, "FEAT-ACME-01")
    await details.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state) == ("detail", "succeeded")
    used = await prompts_used(service, run.id)
    assert {"ste.md", "revise-system.md", "revise.md", "details.md"} <= used
    ((_, system, _, session),) = fake.sessions
    assert system.removeprefix(ste_system() + "\n\n").startswith(
        "You are writing a Feature Requirements Document."
    )
    (prompt,) = session.prompts
    assert "Draft the requirements, acceptance criteria and NFRs of FEAT-ACME-01." in prompt
    parent = prompt.split("# The parent document")[1].split("# The items on the document")[0]
    assert "No lost orders" in parent and G1 in parent


async def test_draft_details_needs_a_feature_of_the_document(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd = await extracted(service, meridian_store)
    with pytest.raises(ValueError, match="^FEAT-ACME-99 is not a feature of this document$"):
        await runner(service, FakeEngine([])).start_details(frd.id, "FEAT-ACME-99")
    assert [r.verb for r in await service.runs_for(frd.id)] == []


async def test_only_a_document_with_a_child_type_is_extracted(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd = await extracted(service, meridian_store)
    refused = "^Only a document with a child type can be extracted$"
    with pytest.raises(ValueError, match=refused):
        await service.extract_base(frd.id)
    with pytest.raises(ValueError, match=refused):
        await runner(service, FakeEngine([])).start_extract(frd.id, operator())
    assert await service.runs_for(frd.id) == []


async def test_a_feature_and_its_user_story_are_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    story = "As a clerk, I want lost orders found, so that customers get them."
    output = {
        "suggestions": [
            {
                "reason": f"Per {G1}.",
                "changes": [
                    await feature(meridian_store, prd_id, 1, G1),
                    {"section": "user-stories", "action": "insert", "block_id": None,
                     "after": None, "markdown": story},
                ],
            },
            {"reason": f"Per {G2}.", "changes": [await feature(meridian_store, prd_id, 2, G2)]},
        ],
        "review_items": [],
    }  # fmt: skip
    extracts = runner(service, FakeEngine([turn(output)]))

    run = await extracts.start_extract(prd_id, operator())
    await extracts.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    [frd] = await meridian_store.children_of(prd_id)
    await accept_all(service, frd.id)
    assert [
        b.markdown for b in (await latest(meridian_store, frd.id)).narrative["user-stories"]
    ] == [story]


async def test_a_bad_detail_is_repaired_in_the_next_turn_and_a_detail_gets_no_web(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd = await extracted(service, meridian_store)

    def details_of(feature_id: str) -> Any:
        requirement = {"label": "R1", "statement": "It tracks.", "feature": feature_id}
        criterion = {"label": "A1", "requirement": "R1",
                     "criterion": {"shape": "invariant", "always": "tracked"}}  # fmt: skip
        changes = [
            change("functional-requirements", requirement),
            change("acceptance-criteria", criterion),
        ]
        return turn(
            {"suggestions": [{"reason": "Details.", "changes": changes}], "review_items": []}
        )

    fake = FakeEngine(
        [details_of("FEAT-ACME-99"), details_of("FEAT-ACME-01")],
        caps=EngineCapabilities(web_search="gated", fetch_url="gated"),
    )
    details = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True)
    )

    run = await details.start_details(frd.id, "FEAT-ACME-01")
    await details.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.attempts) == ("detail", "succeeded", 2)
    assert fake.webs == [None]
    ((_, _, _, session),) = fake.sessions
    assert "ref-unresolved — functional-requirements/REQ-ACME-001/feature" in session.prompts[1]
    assert len([s for s in await service.suggestions(frd.id) if s.row.state == "waiting"]) == 1
