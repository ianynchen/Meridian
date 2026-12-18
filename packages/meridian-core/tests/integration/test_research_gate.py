"""The gate and the use of the research (docs/components/research.md §4.5): the options run
waits for the research or the owner's skip and for each blocking research question; a
decision cannot rest on a claim that states no fact."""

from uuid import UUID

import pytest
from test_decisions_runner import ratified_tdd
from test_describe_runner import tdd
from test_research_runner import SubjectEngine, claim, found, research, runner

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.authoring import StoredContent

WAIT = "Run the research or skip it first"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def researched(service: AuthoringService, doc_id: UUID, *ask: dict[str, str]) -> None:
    fake = SubjectEngine({"libraries": [found(claim(), ask=list(ask))]})
    runs = runner(service, fake)
    await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()


async def test_options_wait_for_the_research_or_the_owners_skip(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    runs = runner(service, SubjectEngine({}))

    with pytest.raises(ValueError, match=f"^{WAIT}"):
        await runs.start_options(doc_id)

    await researched(service, doc_id)
    started = await runs.start_options(doc_id)
    assert started.verb == "options"
    await runs.wait_idle()


async def test_the_owner_skips_the_research_with_a_reason(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    await researched(service, doc_id)
    with pytest.raises(ValueError, match="human"):
        await service.research.skip_research(doc_id, "No time.", agent())
    with pytest.raises(ValueError, match="reason"):
        await service.research.skip_research(doc_id, " ", operator())

    await service.research.skip_research(doc_id, "The team knows this stack.", operator())

    claims = await research(service, doc_id)
    # a subject with claims keeps them; each other subject gets one `skipped` claim
    assert [(c["subject"], c["status"]) for c in claims] == [
        ("libraries", "cited"),
        ("existing", "skipped"),
        ("decisions", "skipped"),
        ("architecture", "skipped"),
        ("pitfalls", "skipped"),
    ]
    assert claims[1]["claim"] == "Skipped by the owner: The team knows this stack."
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    assert view.latest_revision.saved_by == operator().as_str()
    assert (
        view.latest_revision.note == "Research skipped: existing, decisions, architecture, pitfalls"
    )
    with pytest.raises(ValueError, match="^Each subject has research or a skip"):
        await service.research.skip_research(doc_id, "Again.", operator())


async def test_options_wait_for_each_blocking_research_question(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    ask = {"question": "What is the rate limit of the roster API?", "rating": "blocking"}
    await researched(service, doc_id, ask)
    runs = runner(service, SubjectEngine({}))

    with pytest.raises(ValueError, match="^The research has 1 open blocking question"):
        await runs.start_options(doc_id)

    [item] = (await service.document_view(doc_id)).open_threads
    await service.reply(item.id, "100 calls a minute.", operator())
    await service.accept_item(item.id, operator())
    assert (await runs.start_options(doc_id)).verb == "options"
    await runs.wait_idle()


async def test_a_decision_cannot_rest_on_a_claim_that_states_no_fact(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    await researched(service, doc_id)
    await service.research.skip_research(doc_id, "Known stack.", operator())
    cited, skipped = (await research(service, doc_id))[:2]
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None

    def decision(rests_on: object) -> dict[str, object]:
        return {"question": "Which queue call?", "state": "decided", "alternatives": "push_all",
                "choice": "push_many", "rationale": "push_all is deprecated.",
                "research": [rests_on]}  # fmt: skip

    await service.add_item(
        doc_id,
        "design-decisions",
        decision(skipped["id"]),
        base_seq=view.latest_revision.seq,
        actor=operator(),
    )
    reasons = (await service.gate(doc_id)).reasons
    rests = [r for r in reasons if "states no fact" in r]
    assert len(rests) == 1 and rests[0].endswith(
        f"rests on {skipped['id']}, which states no fact (skipped)"
    )

    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None
    stored = StoredContent.model_validate(latest.content)
    [item] = stored.structured["design-decisions"]
    await service.save(
        doc_id,
        base_seq=latest.seq,
        proposal_id=None,
        edits=[
            BlockEdit(
                block_id=str(item["block_id"]),
                fields=decision(cited["id"]),
            )
        ],
        actor=operator(),
    )
    assert not [r for r in (await service.gate(doc_id)).reasons if "states no fact" in r]


async def test_research_and_a_skip_never_touch_a_ratified_document_or_a_prd(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    # a new revision would take the ratification off (review of 2026-12-02)
    decided = await ratified_tdd(service, meridian_store)
    runs = runner(service, SubjectEngine({}))
    ratified = "^A ratified document is not researched"
    with pytest.raises(ValueError, match=ratified):
        await runs.start_research(decided, [], ["libraries"])
    with pytest.raises(ValueError, match=ratified):
        await service.research.skip_research(decided, "Too late.", operator())
    frd = (await service.document_view(decided)).document.parent_id
    assert frd is not None
    prd = (await service.document_view(frd)).document.parent_id
    assert prd is not None
    # a ratified PRD takes no research either (research.md §12 item 7)
    with pytest.raises(ValueError, match=ratified):
        await service.research.skip_research(prd, "No research for a PRD.", operator())
    assert (await service.document_view(decided)).document.state == "ratified"


async def test_a_skip_reason_that_names_an_unknown_id_is_refused_clearly(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    with pytest.raises(ValueError, match="^the reason names an id of no item"):
        await service.research.skip_research(doc_id, "As DD-ACME-77 says.", operator())


async def test_an_advisory_research_question_does_not_hold_the_options(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    await researched(service, doc_id, {"question": "Which log level?", "rating": "advisory"})
    runs = runner(service, SubjectEngine({}))
    assert (await runs.start_options(doc_id)).verb == "options"
    await runs.wait_idle()
