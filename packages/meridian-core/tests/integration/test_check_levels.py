"""Two check levels: a save needs only the always-must-hold checks; completeness is read
at the gate (journey §2, DEC-0020 rule 8)."""

from typing import Any
from uuid import UUID

import pytest
from binnacle_core import Actor

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import ChecksFailed, RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.checks import COMPLETENESS_CODES, ITEM_CODES
from meridian.application.identity import operator
from meridian.domain.docmodel import ReviewItem

AGENT = Actor("agent", "prd-assistant")
ENGINE = Actor("engine", "meridian")
DECL = load_declaration()
GOAL = {"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}


def payload(**narrative: list[str]) -> dict[str, Any]:
    return {
        "narrative": narrative,
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [GOAL],
        },
        "review_items": [],
    }


FULL = {"business-problem": ["Orders get lost."], "product-description": ["A tracker."]}


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


async def saved(service: AuthoringService, narrative: dict[str, list[str]]) -> UUID:
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload(**narrative), AGENT)
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    for request in await service.review_requests(doc.id):
        await service.complete_review(doc.id, request.id, actor=ENGINE)
    return doc.id


def test_levels_are_disjoint():
    assert COMPLETENESS_CODES == {
        "section-missing",
        "ref-uncovered",
        "tag-uncovered",
        "choice-none",
        "choice-open",
        "settle-open",
        "flow-error-unhandled",
        "flow-implements-unknown",
        "system-missing",
        "repo-missing",
    }
    assert not COMPLETENESS_CODES & ITEM_CODES


async def test_incomplete_save_succeeds_and_the_gate_names_the_section(service: AuthoringService):
    doc_id = await saved(service, {"business-problem": ["Orders get lost."]})
    status = await service.gate(doc_id)
    title = next(
        s.title for s in DECL.document_type("prd").sections if s.id == "product-description"
    )
    assert status.can_ratify is False
    assert status.revision_seq == 1
    assert status.reasons == (f"{title}: required section is empty",)
    with pytest.raises(RatificationRefused, match=f"^{title}: "):
        await service.ratify(doc_id, revision_seq=1, actor=operator())


async def test_clean_reviewed_document_can_ratify(service: AuthoringService):
    doc_id = await saved(service, FULL)
    status = await service.gate(doc_id)
    assert (status.can_ratify, status.reasons, status.revision_seq) == (True, (), 1)


async def test_gate_reasons_before_any_revision_and_with_a_live_draft(service: AuthoringService):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    assert (await service.gate(doc.id)).reasons == ("No saved revision yet",)
    await service.submit_draft(doc.id, payload(**FULL), AGENT)
    assert (await service.gate(doc.id)).reasons == (
        "No saved revision yet",
        "A suggestion is waiting",
    )


async def test_raise_items_ignores_completeness(service: AuthoringService):
    doc_id = await saved(service, {"business-problem": ["Orders get lost."]})
    item = ReviewItem(kind="question", rating="advisory", section="goals", item=None, note="Why?")
    await service.raise_items(doc_id, [item], AGENT)


async def test_always_must_hold_checks_still_refuse_a_save(service: AuthoringService):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    twice = payload(**FULL)
    twice["structured"]["goals"] = [GOAL, GOAL]
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(doc.id, twice, AGENT)
    assert "id-duplicate" in {f.code for f in err.value.findings}


def option(n: int, state: str, why: str | None = None) -> dict[str, Any]:
    item = {"name": "x", "summary": "x", "components": "x", "decisions": "x", "nfr_fit": "x",
            "risks": "x", "current_cost": "x", "state": state}  # fmt: skip
    if why:
        item["why_rejected"] = why
    return item


async def tdd_with_options(
    service: AuthoringService, store: MeridianStore, *states: tuple[str, str | None]
) -> UUID:
    from test_describe_runner import tdd

    doc_id = await tdd(service, store)
    for n, (state, why) in enumerate(states, 1):
        seq = (await store.latest_revision(doc_id)).seq  # type: ignore[union-attr]
        await service.add_item(
            doc_id, "solution-options", option(n, state, why), base_seq=seq, actor=operator()
        )
    for request in await service.review_requests(doc_id):
        await service.complete_review(doc_id, request.id, actor=ENGINE)
    return doc_id


async def choice_reasons(service: AuthoringService, doc_id: UUID) -> list[str]:
    return [r for r in (await service.gate(doc_id)).reasons if "neither" in r or "no item is" in r
            or "only one" in r]  # fmt: skip


async def test_the_gate_refuses_an_option_still_candidate(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd_with_options(service, meridian_store, ("chosen", None), ("candidate", None))
    (reason,) = await choice_reasons(service, doc_id)
    assert reason.endswith("is neither chosen nor rejected")
    with pytest.raises(RatificationRefused, match="is neither chosen nor rejected"):
        await service.ratify(doc_id, revision_seq=(await service.gate(doc_id)).revision_seq,
                             actor=operator())  # fmt: skip


async def test_the_gate_passes_the_choice_when_the_rest_are_rejected(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd_with_options(
        service, meridian_store, ("chosen", None), ("rejected", "Slower.")
    )
    assert await choice_reasons(service, doc_id) == []
