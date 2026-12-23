"""The gate and the review prompt of a deciding document read Binnacle (TDD slice 4, Task 3)."""

from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from binnacle_core import Binnacle, Decision
from test_decisions_runner import ratified_tdd
from test_draft_runner import FakeEngine
from test_review_coherence import answers
from test_review_runner import review
from test_revise_runner import saved_prd, turn
from test_store_parent_state import ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.authoring.render import quotable_texts
from meridian.application.authoring.service import NOT_CHECKED
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.sweep import DecisionSweep, Draft, copy_in, decision_id, sweep_items
from meridian.application.systems.service import SystemsService
from meridian.domain.authoring import StoredContent


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
async def sweep(store: Binnacle, meridian_store: MeridianStore) -> DecisionSweep:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DecisionSweep(store, DomainsService(meridian_store, store), meridian_store)


@pytest.fixture
async def decisions(
    store: Binnacle, meridian_store: MeridianStore, sweep: DecisionSweep, tmp_path: Path
) -> AsyncIterator[RunDecisions]:
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    reads = DocumentReads(meridian_store)
    yield RunDecisions(
        reads,
        DocumentScopes(reads, systems),
        AwaitingDesign(reads, store, meridian_store),
        systems,
        sweep,
    )
    await systems.aclose()


async def review_prompt(
    service: AuthoringService,
    sweep: DecisionSweep | None,
    doc_id: UUID,
    decisions: RunDecisions | None = None,
) -> str:
    fake = FakeEngine([turn(review())])
    runs = DraftRunner(service, load_declaration(), fake, sweep=sweep, decisions=decisions)
    chains = RunCoordinator(runs)
    await service.request_review(doc_id, operator())
    await chains.start_review(doc_id)
    await chains.wait_idle()
    return fake.sessions[0][3].prompts[0]


async def record(service: AuthoringService, sweep: DecisionSweep, tdd_id: UUID) -> list[UUID]:
    """Record every item of the TDD's latest ratification; return the decision ids."""
    ratification = await service.latest_ratification(tdd_id)
    assert ratification is not None
    stored = await service.stored_revision(ratification.revision_id)
    items = sweep_items(load_declaration().document_type("tdd"), stored.structured)
    drafts = [Draft(i.item_id, f"ctx {i.item_id}", f"out {i.item_id}", "r", (), "c") for i in items]
    await sweep.record(document_id=tdd_id, title="T", run_id=uuid4(), items=items, drafts=drafts)
    return [decision_id(tdd_id, i) for i in items]


async def test_the_tdd_gate_names_what_it_cannot_check(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await ratified_tdd(service, meridian_store)
    status = await service.gate(tdd_id)
    assert status.not_checked == NOT_CHECKED
    assert NOT_CHECKED == (
        "The architecture delta against the code: Sextant is absent (FR-2.1, FR-3.5).",
        "The design against the system model: the node store is absent (FR-2.1).",
    )


async def test_not_checked_does_not_change_can_ratify(
    service: AuthoringService, meridian_store: MeridianStore
):
    from test_tdd_ratify import chain, complete_tdd

    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id, state="pending")
    status = await service.gate(tdd_id)
    assert not status.can_ratify and status.not_checked == NOT_CHECKED


async def test_an_frd_and_a_prd_gate_have_no_not_checked(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    assert (await service.gate(prd_id)).not_checked == ()
    assert (await service.gate(frd_id)).not_checked == ()


async def test_the_tdd_review_lists_promoted_and_provisional_decisions(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
    decisions: RunDecisions,
):
    tdd_id = await ratified_tdd(service, meridian_store)
    first, second = await record(service, sweep, tdd_id)
    source = (await store.get_many([first]))[0]
    await store.promote_refined([first], copy_in(source, "architecture"), operator())
    prompt = await review_prompt(service, sweep, tdd_id, decisions)
    promoted, provisional = prompt.split("Promoted decisions (standing):\n")[1].split(
        "\n\nProvisional decisions (recorded, not promoted yet):\n"
    )
    provisional = provisional.split("\n\nWhat this review")[0]
    # Promotion makes a long-term record with its own id; read both lists from Binnacle.
    (p,), (w,) = await decisions.for_document(tdd_id), await sweep.provisional()
    assert promoted == f"- {p.decision_id}: {p.outcome} (context: {p.scenario})"
    assert provisional == f"- {w.decision_id}: {w.outcome} (context: {w.scenario})"
    assert w.decision_id == second and p.outcome.endswith("OPT-ACME-01")
    assert all(f"- {line}" in prompt for line in NOT_CHECKED)
    assert "class `conflict`" in prompt and "`advisory`" in prompt


async def test_with_no_promoted_decision_the_review_says_so(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    decisions: RunDecisions,
):
    tdd_id = await ratified_tdd(service, meridian_store)
    prompt = await review_prompt(service, sweep, tdd_id, decisions)
    assert "Binnacle holds no promoted decision that applies to this document." in prompt


async def test_with_no_sweep_the_review_says_binnacle_is_absent(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await ratified_tdd(service, meridian_store)
    prompt = await review_prompt(service, None, tdd_id)
    assert "Binnacle is absent, so the document is not checked against its decisions." in prompt
    assert "Promoted decisions" not in prompt
    assert all(f"- {line}" in prompt for line in NOT_CHECKED)


async def test_an_frd_and_a_prd_review_have_the_decisions_part_under_v30(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    decisions: RunDecisions,
):
    _, frd_id = await ratified_frd(service, meridian_store)
    prd_id = await saved_prd(service)
    for prompt in (
        await review_prompt(service, sweep, frd_id, decisions),
        await review_prompt(service, sweep, prd_id, decisions),
        await review_prompt(service, None, prd_id),
    ):
        assert "Binnacle" in prompt
        assert "Sextant" not in prompt and "cannot check" not in prompt
    tdd_prompt = await review_prompt(
        service, sweep, await ratified_tdd(service, meridian_store), decisions
    )
    assert "What this review cannot check:\n- The architecture delta" in tdd_prompt


# MERIDIAN-222: a conflict between the document and a promoted decision holds Ratify.


def flag(cls: str, quote: str, other: str | None = None) -> dict[str, object]:
    return {"kind": "finding", "rating": "blocking", "section": "key-flows", "item": None,
            "note": "The text and the decision disagree.", "class": cls,
            "quote": quote, "quote_other": other}  # fmt: skip


async def reviewed_with_decision(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
    decisions: RunDecisions,
    make: Callable[[str, Decision, Decision], list[dict[str, object]]],
    *,
    rated: bool = False,
    explain: bool = False,
) -> tuple[UUID, Any]:
    """Review a ratified TDD that has one promoted and one provisional decision. `make` gets a
    quote of the TDD, the promoted decision and the provisional one; returns (id, run)."""
    tdd_id = await ratified_tdd(service, meridian_store)
    first, _ = await record(service, sweep, tdd_id)
    source = (await store.get_many([first]))[0]
    await store.promote_refined([first], copy_in(source, "architecture"), operator())
    (p,), (w,) = await decisions.for_document(tdd_id), await sweep.provisional()
    content = StoredContent.model_validate(
        (await meridian_store.latest_revision(tdd_id)).content  # type: ignore[union-attr]
    )
    own = quotable_texts(load_declaration(), content)[0]
    script = [turn(review(new_items=make(own, p, w), coherence=answers()))]
    if rated and not explain:  # with `explain`, the only item is a promoted conflict: no rater
        script.append(turn({"ratings": [{"n": 1, "rating": "advisory", "why": "It is minor."}]}))
    if explain:
        entry = {
            "n": 1,
            "background": "B.",
            "plain": "P.",
            "says": [],
            "absent": "A.",
            "effect": "E.",
        }
        script.append(turn({"items": [entry]}))
    fake = FakeEngine(script)
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        sweep=sweep,
        decisions=decisions,
        settings=RunnerSettings(rating_pass=rated, explain_pass=explain),
    )
    chains = RunCoordinator(runs)
    await service.request_review(tdd_id, operator())
    await chains.start_review(tdd_id)
    await chains.wait_idle()
    return tdd_id, next(r for r in await service.runs_for(tdd_id) if r.verb == "review")


async def severities(service: AuthoringService, doc_id: UUID) -> list[tuple[str, str]]:
    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    return [(t.severity, bodies[t.id]) for t in await service.threads(doc_id)]


@pytest.mark.parametrize("swap", [False, True])
async def test_a_conflict_with_a_promoted_decision_is_blocking(
    service, meridian_store, sweep, store, decisions, swap
):
    def make(own: str, p: Decision, _: Decision) -> list[dict[str, object]]:
        pair = (p.outcome, own) if swap else (own, p.outcome)
        return [flag("conflict", *pair)]

    tdd_id, run = await reviewed_with_decision(
        service, meridian_store, sweep, store, decisions, make
    )
    assert run.state == "succeeded"
    assert await severities(service, tdd_id) == [
        ("blocking", "The text and the decision disagree.")
    ]
    assert "1 blocking item open" in (await service.gate(tdd_id)).reasons


@pytest.mark.parametrize(
    "shown",
    [
        "{d.outcome}",
        "{d.scenario}",
        "{d.decision_id}: {d.outcome}",
        "{d.decision_id}: {d.outcome} (context: {d.scenario})",
    ],
)
async def test_a_quote_of_any_part_of_the_line_of_a_decision_matches(
    service, meridian_store, sweep, store, decisions, shown
):
    tdd_id, _ = await reviewed_with_decision(
        service,
        meridian_store,
        sweep,
        store,
        decisions,
        lambda own, p, w: [flag("conflict", own, shown.format(d=p))],
    )
    assert await severities(service, tdd_id) == [
        ("blocking", "The text and the decision disagree.")
    ]


async def test_a_conflict_with_both_quotes_from_a_decision_is_advisory(
    service, meridian_store, sweep, store, decisions
):
    tdd_id, _ = await reviewed_with_decision(
        service,
        meridian_store,
        sweep,
        store,
        decisions,
        lambda own, p, w: [flag("conflict", p.outcome, p.outcome)],
    )
    [(severity, body)] = await severities(service, tdd_id)
    assert (severity, body[:18]) == ("advisory", "(quote not found) ")


async def test_a_missing_finding_quoting_only_a_decision_is_advisory(
    service, meridian_store, sweep, store, decisions
):
    tdd_id, _ = await reviewed_with_decision(
        service,
        meridian_store,
        sweep,
        store,
        decisions,
        lambda own, p, w: [flag("missing", p.outcome)],
    )
    [(severity, body)] = await severities(service, tdd_id)
    assert (severity, body[:18]) == ("advisory", "(quote not found) ")


async def test_the_rating_pass_skips_a_conflict_with_a_promoted_decision(
    service, meridian_store, sweep, store, decisions
):
    tdd_id, run = await reviewed_with_decision(
        service,
        meridian_store,
        sweep,
        store,
        decisions,
        lambda own, p, w: [flag("conflict", own, p.outcome)],
        rated=True,
    )
    assert run.usage["rating"]["rated"] == 0
    assert [s for s, _ in await severities(service, tdd_id)] == ["blocking"]


async def test_the_rating_pass_skips_a_conflict_with_a_provisional_decision(
    service, meridian_store, sweep, store, decisions
):
    """The prompt rates it advisory; a rater could make it blocking."""
    tdd_id, run = await reviewed_with_decision(
        service,
        meridian_store,
        sweep,
        store,
        decisions,
        lambda own, p, w: [flag("conflict", own, w.outcome) | {"rating": "advisory"}],
        rated=True,
    )
    assert run.usage["rating"]["rated"] == 0
    assert await severities(service, tdd_id) == [
        ("advisory", "The text and the decision disagree.")
    ]


async def test_a_conflict_with_a_promoted_decision_is_explained_not_rated(
    service, meridian_store, sweep, store, decisions
):
    _, run = await reviewed_with_decision(
        service,
        meridian_store,
        sweep,
        store,
        decisions,
        lambda own, p, w: [flag("conflict", own, p.outcome)],
        rated=True,
        explain=True,
    )
    assert run.usage["rating"]["rated"] == 0
    assert run.usage["explain"]["explained"] == 1
