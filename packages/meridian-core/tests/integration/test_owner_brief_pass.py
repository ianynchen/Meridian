"""The owner brief (owner-brief §3, MERIDIAN-89): after a review of a TDD or a low-level TDD
stores its items, an `owner_brief` session writes a five-part brief of the reviewed revision;
code checks its citations and decision ids, resolves each citation to its document and section,
and stores the brief on the revision."""

from typing import Any
from uuid import UUID

import pytest
import test_describe_runner
from test_builder_pass import built, reviewed
from test_claims import claim, pooled, reading
from test_draft_runner import FakeEngine
from test_explain_pass import explained, part
from test_frd import latest
from test_low_level_sources import low
from test_narrow_review import ADVISORY, CHOICE_OK, fixed
from test_review_coherence import reviewed as reviewed_coherence
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

sources = test_describe_runner.sources  # app.py and db.py in source `app`


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def said(text: str, *cites: str) -> dict[str, Any]:
    return {"text": text, "cites": list(cites)}


def decision(id_: str, *cites: str) -> dict[str, Any]:
    return {"id": id_, "background": "Why it is a question.", "choice": "What was chosen.",
            "effect": "What it means.", "cites": list(cites)}  # fmt: skip


def brief(cite: str, **over: Any) -> EngineTurn:
    """A brief that passes the checks: every statement cites `cite`."""
    parts = {
        "what": [said(f"What {n}.", cite) for n in range(3)],
        "how": [said(f"Step {n}.", cite) for n in range(3)],
        "decisions": [],
        "risks": [],
        "not_built": [],
    }
    return turn({"owner_brief": [{**parts, **over}]})


async def low_level(service: AuthoringService, store: MeridianStore, *, follows: bool) -> UUID:
    """A low-level TDD with one Design Decision of its own and a Design Summary that follows
    the parent TDD's DD-ACME-01 (or none)."""
    doc_id = await low(service, store)
    await add(service, store, doc_id, "design-decisions",
              {"label": "D1", "question": "Retry?", "state": "pending",
               "alternatives": "None."})  # fmt: skip
    summary: dict[str, object] = {"summary": "Serves orders.", "realizes": ["REQ-ACME-001"]}
    if follows:
        summary["follows"] = ["DD-ACME-01"]
    await add(service, store, doc_id, "design-summary", summary)
    return doc_id


class Blocks:
    """The block ids a brief cites: the low-level TDD's Design Summary and Design Decision,
    and the parent TDD's DD-ACME-01, with the parent's document id."""

    def __init__(self, own: Any, parent: Any, parent_id: UUID) -> None:
        self.summary = str(own.structured["design-summary"][0]["block_id"])
        self.own_dd = str(own.structured["design-decisions"][0]["block_id"])
        self.own_dd_id = str(own.structured["design-decisions"][0]["id"])
        [dd] = parent.structured["design-decisions"]
        self.parent_dd = str(dd["block_id"])
        self.parent_id = parent_id


async def blocks(service: AuthoringService, store: MeridianStore, doc_id: UUID) -> Blocks:
    own = await latest(store, doc_id)
    parent_id = (await service.document_view(doc_id)).document.parent_id
    assert parent_id is not None
    return Blocks(own, (await service.ancestors(doc_id))["tdd"], parent_id)


async def review(
    service: AuthoringService,
    store: MeridianStore,
    doc_id: UUID,
    *script: Any,
    on: bool = True,
) -> tuple[FakeEngine, Any]:
    """The first review of the low-level TDD (the builder pass first, no item), then
    `script`."""
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(), reviewed(new_items=[]), *script])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(owner_brief_pass=on)
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    return fake, next(r for r in await service.runs_for(doc_id) if r.verb == "review")


async def test_with_the_switch_off_no_owner_brief_session_opens(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low_level(service, meridian_store, follows=True)
    fake, run = await review(service, meridian_store, doc_id, on=False)

    assert run.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    assert "owner_brief" not in run.usage
    assert await service.owner_brief(doc_id) is None


async def test_an_owner_brief_is_stored_on_the_reviewed_revision_with_resolved_citations(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A statement links to a block of this document or of the parent TDD; a decision of the
    parent that the Design Summary follows is kept, with its own block."""
    doc_id = await low_level(service, meridian_store, follows=True)
    b = await blocks(service, meridian_store, doc_id)
    out = brief(
        b.summary,
        decisions=[decision("DD-ACME-01", b.parent_dd), decision(b.own_dd_id, b.own_dd)],
        risks=[said("A risk.", b.parent_dd)],
    )
    fake, run = await review(service, meridian_store, doc_id, out)

    assert run.state == "succeeded"
    assert fake.verbs == ["builder", "review", "owner_brief"]
    usage = run.usage["owner_brief"]
    assert usage["state"] == "ok" and usage["dropped"] == []
    assert usage["counts"] == {"what": 3, "how": 3, "decisions": 2, "risks": 1, "not_built": 0}
    assert {"owner-brief-system.md", "owner-brief.md"} <= set(run.usage["prompts"])
    seq, stored = await service.owner_brief(doc_id)  # type: ignore[misc]
    assert seq == (await meridian_store.latest_revision(doc_id)).seq  # type: ignore[union-attr]
    own = {"document_id": str(doc_id), "section_id": "design-summary", "block_id": b.summary}
    parent = {"document_id": str(b.parent_id), "section_id": "design-decisions",
              "block_id": b.parent_dd}  # fmt: skip
    assert stored["what"][0] == {"text": "What 0.", "cites": [own]}
    assert stored["risks"] == [{"text": "A risk.", "cites": [parent]}]
    assert [(d["id"], d["block"]["block_id"]) for d in stored["decisions"]] == [
        ("DD-ACME-01", b.parent_dd),
        (b.own_dd_id, b.own_dd),
    ]
    _, system, _, session = fake.sessions[2]
    assert "You write the owner brief" in system
    assert [t.name for t in session.tools] == ["read_items"] and session.closed
    prompt = session.prompts[0]
    assert "# The document" in prompt and f"<!-- mdid:{b.summary} -->" in prompt
    # the parent decision it follows, with its block and its text
    follows = prompt.split("# The parent decisions")[1]
    assert b.parent_dd in follows and "Which queue?" in follows


async def test_a_citation_that_is_no_block_and_a_statement_left_with_none_are_dropped(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low_level(service, meridian_store, follows=True)
    b = await blocks(service, meridian_store, doc_id)
    out = brief(b.summary, risks=[said("Kept.", "nope", b.summary), said("Gone.", "nope")])
    _, run = await review(service, meridian_store, doc_id, out)

    usage = run.usage["owner_brief"]
    assert usage["state"] == "ok"
    assert usage["dropped"] == [
        {"part": "risks", "n": 1, "reason": "'nope' is not a block"},
        {"part": "risks", "n": 2, "reason": "'nope' is not a block"},
        {"part": "risks", "n": 2, "reason": "no citation is left"},
    ]
    _, stored = await service.owner_brief(doc_id)  # type: ignore[misc]
    assert [s["text"] for s in stored["risks"]] == ["Kept."]


@pytest.mark.parametrize(
    ("follows", "id_"),
    [(False, "DD-ACME-01"), (True, "COMP-ACME-01")],
    ids=["a-parent-decision-not-followed", "not-a-design-decision"],
)
async def test_a_decision_whose_id_is_not_a_design_decision_of_the_document_or_its_follows_is_dropped(
    service: AuthoringService, meridian_store: MeridianStore, follows: bool, id_: str
):
    doc_id = await low_level(service, meridian_store, follows=follows)
    b = await blocks(service, meridian_store, doc_id)
    _, run = await review(
        service, meridian_store, doc_id, brief(b.summary, decisions=[decision(id_, b.summary)])
    )

    reason = f"{id_!r} is not a Design Decision of the document or its follows"
    assert run.usage["owner_brief"]["dropped"] == [{"part": "decisions", "n": 1, "reason": reason}]
    _, stored = await service.owner_brief(doc_id)  # type: ignore[misc]
    assert stored["decisions"] == []


@pytest.mark.parametrize(
    ("over", "problem"),
    [
        ({"risks": [said(f"Risk {n}.") for n in range(6)]}, "risks has 6 entries; give 0 to 5"),
        ({"how": [said("Step.")] * 2}, "how has 2 entries; give 3 to 8"),
        ({"not_built": [said("Not DD-ACME-01 yet.")]}, "not_built 1: text names DD-ACME-01"),
        ({"not_built": [said("A\rB.")]}, "not_built 1: text contains a control character"),
    ],
    ids=["count-over", "count-under", "id-in-text", "control-character"],
)
async def test_a_failed_check_gets_one_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore, over: dict[str, Any], problem: str
):
    doc_id = await low_level(service, meridian_store, follows=True)
    b = await blocks(service, meridian_store, doc_id)
    fake, run = await review(
        service, meridian_store, doc_id, brief(b.summary, **over), brief(b.summary)
    )

    session = fake.sessions[2][3]
    assert len(session.prompts) == 2 and problem in session.prompts[1]
    assert run.usage["owner_brief"]["state"] == "ok"
    assert await service.owner_brief(doc_id) is not None


async def test_two_failed_turns_store_no_brief_and_leave_the_review_succeeded(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low_level(service, meridian_store, follows=True)
    fake, run = await review(service, meridian_store, doc_id, turn(None), turn(None))

    assert run.state == "succeeded"
    assert len(fake.sessions[2][3].prompts) == 2  # at most 2 turns
    assert run.usage["owner_brief"]["state"] == "failed"
    assert await service.owner_brief(doc_id) is None


async def test_an_empty_what_after_the_drops_stores_no_brief(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low_level(service, meridian_store, follows=True)
    b = await blocks(service, meridian_store, doc_id)
    out = brief(b.summary, what=[said(f"What {n}.", "nope") for n in range(3)])
    _, run = await review(service, meridian_store, doc_id, out)

    usage = run.usage["owner_brief"]
    assert usage["state"] == "failed" and usage["reason"] == (
        "no statement of what has a citation left"
    )
    assert await service.owner_brief(doc_id) is None


async def test_a_tdd_review_runs_the_owner_brief_and_the_explain_session_together(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Neither reads the other's output, so they run at the same time (owner-brief §3.1)."""
    tdd_id, _ = await fixed(service, meridian_store)
    content = await latest(meridian_store, tdd_id)
    cite = str(content.structured["design-summary"][0]["block_id"])

    async def answer(session: Any) -> EngineTurn:  # the engine serves the sessions in any order
        return brief(cite) if "# The parent decisions" in session.prompts[0] else explained(part(1))

    finding_ = {**ADVISORY, "quote": "the team runs it already"}
    fake = FakeEngine([reviewed_coherence(CHOICE_OK, finding_), answer, answer])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(explain_pass=True, owner_brief_pass=True, consistency_pass=False),
    )
    chains = RunCoordinator(runs)
    run = await chains.start_review(tdd_id)
    await chains.wait_idle()
    run = await service.get_run(run.id)

    assert run.state == "succeeded"
    assert sorted(v for v in fake.verbs if v) == ["explain", "owner_brief", "review"]
    assert run.usage["explain"]["state"] == "ok" and run.usage["owner_brief"]["state"] == "ok"
    assert {"owner-brief.md", "explain.md"} <= set(run.usage["prompts"])
    seq, stored = await service.owner_brief(tdd_id)  # type: ignore[misc]
    assert stored["what"][0]["cites"][0]["section_id"] == "design-summary"
    reviewed_rev = await meridian_store.get_revision(run.base_revision_id)  # type: ignore[arg-type]
    assert reviewed_rev is not None and seq == reviewed_rev.seq


async def test_a_heading_cite_is_the_section_and_a_second_decision_with_one_id_is_dropped(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The page has no anchor for a heading: it opens the section. One id is one decision."""
    doc_id = await low_level(service, meridian_store, follows=True)
    b = await blocks(service, meridian_store, doc_id)
    heading = str((await latest(meridian_store, doc_id)).section_headers["risks"])
    two = [decision("DD-ACME-01", b.parent_dd), decision("DD-ACME-01", b.parent_dd)]
    out = brief(b.summary, risks=[said("A risk.", heading)], decisions=two)
    _, run = await review(service, meridian_store, doc_id, out)

    assert run.usage["owner_brief"]["dropped"] == [
        {"part": "decisions", "n": 2, "reason": "a second 'DD-ACME-01'"}
    ]
    _, stored = await service.owner_brief(doc_id)  # type: ignore[misc]
    assert stored["risks"][0]["cites"] == [
        {"document_id": str(doc_id), "section_id": "risks", "block_id": None}
    ]
    assert len(stored["decisions"]) == 1


async def test_a_review_that_attaches_evidence_puts_the_brief_on_the_attach_revision_too(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    """The attach saves the next revision with the same blocks; the brief must not read as
    from an older revision right after the review (owner-brief §3.5)."""
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    pool = next(
        i
        for i in (await latest(meridian_store, doc_id)).structured[DESCRIBE_SECTION]
        if i["entity"] == "#pool"
    )
    before = await meridian_store.latest_revision(doc_id)
    assert before is not None
    await service.request_review(doc_id, operator())
    step = reading("db.py", claims=[claim("It connects once", "true", on_db)])
    fake = FakeEngine([step, brief(str(pool["block_id"]))])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        {name: path for name, (path, _) in sources.items()},
        settings=RunnerSettings(consistency_pass=False, owner_brief_pass=True),
    )
    chains = RunCoordinator(runs)
    run = await chains.start_review(doc_id)
    await chains.wait_idle()
    run = await service.get_run(run.id)

    assert run.state == "succeeded" and run.usage["owner_brief"]["state"] == "ok"
    after = await meridian_store.latest_revision(doc_id)
    assert after is not None and after.seq == before.seq + 1  # the attach revision
    assert after.note == f"Meridian attached 1 evidence marker (review {run.id})"
    seq, _ = await service.owner_brief(doc_id)  # type: ignore[misc]
    assert seq == after.seq
