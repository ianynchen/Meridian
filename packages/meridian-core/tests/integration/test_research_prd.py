"""Research before a PRD's first draft (docs/components/research.md §4.5, §4.7, slice 4):
the claims are revision 1, which holds only the Research section; the draft waits for the
research or the owner's skip, keeps the claims, and gets them in its prompt."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

import pytest
from test_coordinator import FakeClose
from test_describe_runner import sources  # noqa: F401 (fixture)
from test_draft_runner import good, new_prd, payload, prompts_used
from test_research_runner import SubjectEngine, claim, found, nothing, runner

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import engine as engine_actor
from meridian.application.identity import operator
from meridian.application.ports import RunInProgress
from meridian.domain.authoring import StoredContent


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def content(service: AuthoringService, doc_id: UUID) -> StoredContent:
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    return StoredContent.model_validate(view.latest_revision.content)


#: A draft that rests a constraint on the first claim (`RS-ACME-01`, the `features` claim of
#: `prd_research`): it names the claim in `research` and in its text (research-use.md).
CITING = EngineTurn(
    ok=True,
    structured_output=payload(
        structured={
            **payload()["structured"],
            "constraints-assumptions": [
                {
                    "kind": "constraint",
                    "statement": "Show the state of each order, as comparable trackers do"
                    " (RS-ACME-01).",
                    "research": ["RS-ACME-01"],
                }
            ],
        }
    ),
    reason=None,
    usage={},
)


def prd_research(**over: list[Any]) -> SubjectEngine:
    """Each web subject of a PRD finds one fact; the draft session (no subject) drafts."""
    steps: dict[str, list[Any]] = {
        "features": [found(claim("Comparable trackers show the state of each order."))],
        "domain": [found(nothing("Looked for rules that limit order data."))],
        "pitfalls": [found(claim("Trackers that poll too often overload the store."))],
        "": [good()],
    }
    return SubjectEngine(steps | over)


async def test_the_research_of_a_new_prd_is_revision_one_and_the_draft_keeps_it(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await new_prd(service)
    fake = prd_research(**{"": [CITING]})
    runs = runner(service, fake)

    # the draft waits for the research or the owner's skip
    with pytest.raises(ValueError, match="^Run the research or skip it first"):
        await runs.start_prd_draft(doc_id)

    research = await runs.start_research(doc_id, [])
    await runs.wait_idle()

    assert (await service.get_run(research.id)).state == "succeeded"
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    assert (view.latest_revision.seq, view.latest_revision.saved_by) == (1, engine_actor().as_str())
    first = await content(service, doc_id)
    claims = list(first.structured["research"])
    assert [c["subject"] for c in claims] == ["features", "domain", "pitfalls"]
    # only the Research section has content: no other section has an item or a block
    assert all(not items for s, items in first.structured.items() if s != "research")
    assert all(not blocks for blocks in first.narrative.values())
    # the owner's brief is what the research reads: there is no draft yet
    prompt = fake.of("features").prompts[0]
    assert "50% of complaints" in prompt  # the brief's problem (test_draft_runner.BRIEF_PROBLEM)

    draft = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()

    assert (await service.get_run(draft.id)).state == "succeeded"
    # the draft gets the claims and the rule to follow their `use`
    [draft_session] = [s for s in fake.sessions if s.subject == ""]
    assert "Comparable trackers show the state of each order." in draft_session.prompts[0]
    assert "research-use.md" in await prompts_used(service, draft.id)
    view = await service.document_view(doc_id)
    assert view.live_proposal is not None
    proposed = StoredContent.model_validate(view.live_proposal.content)
    assert [c["claim"] for c in proposed.structured["research"]] == [c["claim"] for c in claims]
    assert proposed.section_headers["research"] == first.section_headers["research"]
    # the draft rests a constraint on a claim of revision 1, by its id
    assert claims[0]["id"] == "RS-ACME-01"
    [constraint] = proposed.structured["constraints-assumptions"]
    assert constraint["research"] == ["RS-ACME-01"]
    assert "(RS-ACME-01)" in str(constraint["statement"])
    # a second draft is still refused: the document has content outside the Research section
    await service.save(doc_id, base_seq=1, proposal_id=view.live_proposal.id, actor=operator())
    with pytest.raises(ValueError, match="has a revision"):
        await runs.start_prd_draft(doc_id)


async def test_the_owner_skips_the_research_of_a_new_prd(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await new_prd(service)
    with pytest.raises(ValueError, match="human"):
        await service.research.skip_research(doc_id, "No time.", engine_actor())
    assert (
        await service.research.skip_research(doc_id, "A small internal tool.", operator()) is None
    )

    # no revision: the skip is a research run, and the first draft carries it
    view = await service.document_view(doc_id)
    assert view.latest_revision is None
    [skip] = await service.runs_for(doc_id)
    assert (skip.verb, skip.state) == ("research", "succeeded")
    assert await service.research.creation_skip(doc_id) == ("A small internal tool.", operator())
    runs = runner(service, prd_research(**{"": [good(), good()]}))
    draft = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()
    assert (await service.get_run(draft.id)).state == "succeeded"
    view = await service.document_view(doc_id)
    assert view.live_proposal is not None
    proposed = StoredContent.model_validate(view.live_proposal.content)
    assert [(c["subject"], c["status"]) for c in proposed.structured["research"]] == [
        ("features", "skipped"),
        ("domain", "skipped"),
        ("pitfalls", "skipped"),
        ("existing", "skipped"),
    ]
    assert {c["claim"] for c in proposed.structured["research"]} == {
        "Skipped by the owner: A small internal tool."
    }

    # a reject and a redraft: the redraft carries the skip too
    await service.reject_proposal(doc_id, "Too long.", operator())
    redraft = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()
    assert (await service.get_run(redraft.id)).state == "succeeded"
    view = await service.document_view(doc_id)
    assert view.live_proposal is not None
    accepted = await service.save(
        doc_id, base_seq=None, proposal_id=view.live_proposal.id, actor=operator()
    )
    assert accepted.seq == 1
    assert {c["status"] for c in (await content(service, doc_id)).structured["research"]} == {
        "skipped"
    }


async def test_the_rule_skips_every_subject_of_a_new_prd_and_the_draft_carries_it(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """The rule's skip (research-skip spec, `rule` mode): the engine records it, and each
    subject's claim keeps its own reason."""
    doc_id = await new_prd(service)
    reasons = {
        "features": "The brief names no comparable product.",
        "domain": "Orders here carry no personal data.",
        "pitfalls": "The brief names no outside service.",
        "existing": "No source was chosen.",
    }
    with pytest.raises(ValueError, match="a skip needs a reason"):
        await service.research.skip_by_rule(doc_id, {"features": " "})
    assert await service.research.skip_by_rule(doc_id, reasons) is None

    # no revision: the skip is a research run by the engine, and the first draft carries it
    assert (await service.document_view(doc_id)).latest_revision is None
    [skip] = await service.runs_for(doc_id)
    assert (skip.verb, skip.state) == ("research", "succeeded")
    assert (skip.usage or {})["result"] == (
        "Research skipped by the rule: features, domain, pitfalls, existing."
    )
    assert await service.research.creation_skip(doc_id) == (reasons, engine_actor())
    with pytest.raises(ValueError, match="nothing is left to skip"):
        await service.research.skip_research(doc_id, "Again.", operator())
    runs = runner(service, prd_research())
    draft = await runs.start_prd_draft(doc_id)
    await runs.wait_idle()
    assert (await service.get_run(draft.id)).state == "succeeded"
    view = await service.document_view(doc_id)
    assert view.live_proposal is not None
    proposed = StoredContent.model_validate(view.live_proposal.content)
    assert [(c["subject"], c["status"], c["claim"]) for c in proposed.structured["research"]] == [
        (s, "skipped", f"Skipped by the rule: {why}") for s, why in reasons.items()
    ]


async def test_the_prd_sequence_drafts_after_the_research_unless_a_blocking_question_waits(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await new_prd(service)
    chains = RunCoordinator(runner(service, prd_research()))

    await chains.start_prd(doc_id, [])
    await chains.wait_idle()

    assert [r.verb for r in await service.runs_for(doc_id)] == ["draft", "research"]

    held = await new_prd(service)
    ask = {"question": "Which markets does the tracker serve?", "rating": "blocking"}
    fake = prd_research(domain=[found(nothing(), ask=[ask])])
    runs = runner(service, fake)
    chains = RunCoordinator(runs)
    await chains.start_prd(held, [])
    await chains.wait_idle()

    # the draft waits for the owner's answer
    assert [r.verb for r in await service.runs_for(held)] == ["research"]
    with pytest.raises(ValueError, match="^The research has 1 open blocking question"):
        await runs.start_prd_draft(held)

    # the owner answers and closes the question; the draft gets the question and the answer,
    # as there is no content yet that an answer run could change
    [item] = (await service.document_view(held)).open_threads
    await service.reply(item.id, "Only the home market for now.", operator())
    await service.accept_item(item.id, operator())
    draft = await runs.start_prd_draft(held)
    await runs.wait_idle()
    assert (await service.get_run(draft.id)).state == "succeeded"
    [session] = [s for s in fake.sessions if s.subject == ""]
    assert "Which markets does the tracker serve?" in session.prompts[0]
    assert "Only the home market for now." in session.prompts[0]


async def test_a_swap_during_research_starts_the_draft_on_the_new_runner(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """The research works on the runner it started on; the draft after it starts on the
    runner current when the research ends; the old engine closes only after its run ends."""
    doc_id = await new_prd(service)
    old = prd_research(**{"": []})  # no draft session on the old engine
    new = SubjectEngine({"": [good()]})
    states: list[str] = []

    async def close_old() -> None:  # records the research run's state when the engine closes
        states.append((await service.get_run(research.id)).state)

    chains = RunCoordinator(runner(service, old), close_old)
    research = await chains.start_prd(doc_id, [])
    chains.swap(runner(service, new), FakeClose())
    await chains.wait_idle()

    assert [r.verb for r in await service.runs_for(doc_id)] == ["draft", "research"]
    assert sorted(s.subject for s in old.sessions) == ["domain", "features", "pitfalls"]
    assert [s.subject for s in new.sessions] == [""]
    assert states == ["succeeded"]


async def test_a_swap_to_web_off_gives_later_research_no_web(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    old = prd_research(existing=[found(nothing("Looked for the current order code."))])
    chains = RunCoordinator(runner(service, old, sources, web=True), FakeClose())
    await chains.start_prd(await new_prd(service), ["app"])
    later = prd_research(
        existing=[found(nothing("Looked for the current order code."))], **{"": [good(), good()]}
    )
    chains.swap(runner(service, later, sources, web=False), FakeClose())  # the run is working
    await chains.wait_idle()
    # the run that started before the swap keeps its web subjects
    assert len([w for w in old.webs if w is not None]) == 3
    assert [s.subject for s in later.sessions] == [""]  # only the draft step is on the new runner

    await chains.start_prd(await new_prd(service), ["app"])
    await chains.wait_idle()
    # the sessions open (local and web-off subjects), and none has web
    researching = [w for s, w in zip(later.sessions, later.webs, strict=True) if s.subject]
    assert len(researching) == 4 and all(w is None for w in researching)


async def test_the_existing_subject_of_a_prd_is_local_research_with_the_sources(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    doc_id = await new_prd(service)
    fake = prd_research(existing=[found(nothing("Looked for the current order code."))])
    runs = runner(service, fake, sources)

    await runs.start_research(doc_id, ["app"])
    await runs.wait_idle()

    session = fake.of("existing")
    assert fake.webs[fake.sessions.index(session)] is None  # local research: no web
    assert [t.name for t in session.tools][:3] == ["list_files", "read_file", "search"]
    # a PRD has no Current Architecture: no Describe follows
    assert "describe" not in [r.verb for r in await service.runs_for(doc_id)]


async def test_with_web_access_off_and_no_source_no_research_is_possible(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await new_prd(service)
    fake = prd_research()
    runs = runner(service, fake, web=False)
    chains = RunCoordinator(runs)

    research = await chains.start_prd(doc_id, [])
    await chains.wait_idle()

    # no session starts, no claim is stored, and the draft waits for the owner's skip
    assert fake.sessions == []
    row = await service.get_run(research.id)
    assert (row.state, row.reason) == (
        "failed",
        "No research was possible: web access is off and no source was chosen",
    )
    assert (await service.document_view(doc_id)).latest_revision is None
    assert [r.verb for r in await service.runs_for(doc_id)] == ["research"]
    with pytest.raises(ValueError, match="^Run the research or skip it first"):
        await runs.start_prd_draft(doc_id)
    await service.research.skip_research(doc_id, "No web here.", operator())
    with pytest.raises(ValueError, match="nothing is left to skip"):
        await service.research.skip_research(doc_id, "Again.", operator())
    await runs.start_prd_draft(doc_id)
    await runs.wait_idle()


async def test_a_draft_asked_while_the_research_runs_is_409(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await new_prd(service)
    runs = runner(service, prd_research())
    await runs.start_research(doc_id, [])
    with pytest.raises(RunInProgress):
        await runs.start_prd_draft(doc_id)
    await runs.wait_idle()


async def test_with_web_access_off_and_a_source_the_web_subjects_say_web_was_off(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    doc_id = await new_prd(service)
    fake = prd_research(existing=[found(nothing("Looked for the current order code."))])
    runs = runner(service, fake, sources, web=False)

    run = await runs.start_research(doc_id, ["app"])
    await runs.wait_idle()

    assert fake.webs == [None] * 4
    assert "Web access is off" in fake.of("features").prompts[0]
    assert str((await service.get_run(run.id)).usage["result"]).endswith(  # type: ignore[index]
        "Web access was off."
    )
