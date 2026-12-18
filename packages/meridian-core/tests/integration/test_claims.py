"""The claim list (design-review-loop §6): a review lists each statement about today's system
with its cite or none. Code checks each claim; for a `true` one, code attaches the marker in
one `engine:meridian` revision that opens no review request; a `false` one needs a finding."""

from typing import Any
from uuid import UUID

import pytest
import test_describe_runner
from test_describe_runner import cite, runner
from test_draft_runner import FakeEngine, FakeSession
from test_evidence_review import described, review
from test_revise_runner import turn
from test_tdd_ratify import add, chain, complete_tdd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.review import _text_hash
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

sources = test_describe_runner.sources  # app.py and db.py in source `app`
TO_READ = "# The evidence to read"
POOL = "A Postgres pool. It connects once. It is small."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def claim(quote: str, verdict: str, cite_: str | None) -> dict[str, Any]:
    return {"quote": quote, "verdict": verdict, "cite": cite_, "note": "Read at the commit."}


def groups_of(prompt: str) -> list[str]:
    """The group ids of the prompt's part "Coherence groups"."""
    if "\n\nCoherence groups" not in prompt:
        return []
    part = prompt.split("\n\nCoherence groups")[1].split("\n\n")[0]
    return [line[2:].split(" (")[0] for line in part.splitlines() if line.startswith("- ")]


def reading(*paths: str, **output: Any) -> Any:
    """A review step that reads `paths` of source `app`, answers every coherence group `ok`,
    and gives `output`."""

    async def step(session: FakeSession) -> EngineTurn:
        read = {t.name: t for t in session.tools}["read_file"].handler
        for path in paths:
            await read(source="app", path=path)
        groups = groups_of(session.prompts[-1])
        coherence = [{"group": g, "result": "ok", "note": "One line."} for g in groups]
        return turn(review(**({"coherence": coherence} if groups else {}), **output))

    return step


async def run_review(
    service: AuthoringService, doc_id: UUID, sources: dict[str, Any], *script: Any
) -> tuple[Any, list[str]]:
    await service.request_review(doc_id, operator())
    fake = FakeEngine(list(script))
    runs = runner(service, fake, sources)
    chains = RunCoordinator(runs)
    run = await chains.start_review(doc_id)
    await chains.wait_idle()
    ((_, _, _, session),) = fake.sessions
    return await service.get_run(run.id), session.prompts


async def pooled(
    service: AuthoringService, store: MeridianStore, sources: dict[str, Any]
) -> tuple[UUID, str, str]:
    """The described TDD (its cites verified by one review) and an owner's entry `#pool` that
    cites app.py and states two more facts with no cite of their own."""
    doc_id, on_app, on_db = await described(service, store, sources)
    entry = {"entity": "#pool", "kind": "dependency", "description": POOL,
             "as_of": "2026-11-17", "evidence": [on_app]}  # fmt: skip
    await add(service, store, doc_id, DESCRIBE_SECTION, entry)
    checks = [{"evidence": c, "result": "verified"} for c in (on_app, on_db)]
    run, _ = await run_review(service, doc_id, sources, turn(review(evidence_checks=checks)))
    assert run.state == "succeeded"
    return doc_id, on_app, on_db


async def pool(store: MeridianStore, doc_id: UUID) -> dict[str, Any]:
    row = await store.latest_revision(doc_id)
    assert row is not None
    stored = StoredContent.model_validate(row.content)
    return next(dict(i) for i in stored.structured[DESCRIBE_SECTION] if i["entity"] == "#pool")


async def test_true_claim_attaches_the_marker_after_the_sentence(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    before = await meridian_store.latest_revision(doc_id)
    assert before is not None

    run, _ = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", claims=[claim("It connects once", "true", on_db)]),
    )

    assert run.state == "succeeded"
    after = await meridian_store.latest_revision(doc_id)
    assert after is not None and after.seq == before.seq + 1
    assert after.saved_by == "engine:meridian"
    assert after.note == f"Meridian attached 1 evidence marker (review {run.id})"
    assert (await pool(meridian_store, doc_id))["description"] == (
        f"A Postgres pool. It connects once. [evidence: {on_db}] It is small."
    )
    # the attach is no change for a narrow re-check (design-review-loop §4)
    assert await service.changed_since(doc_id, before.id) == frozenset()


async def test_a_claim_quote_that_differs_in_backticks_passes(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    """Backticks do not count in a quote, as for `quoted`; the marker then goes at the end
    of the field (the attach shortcut for a quote that matches only when normalized)."""
    doc_id, _, on_db = await pooled(service, meridian_store, sources)

    run, _ = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", claims=[claim("It connects `once`", "true", on_db)]),
    )

    assert (run.state, run.attempts) == ("succeeded", 1)
    assert (await pool(meridian_store, doc_id))["description"] == f"{POOL} [evidence: {on_db}]"


async def test_attach_opens_no_review_request_and_ratify_on_the_new_seq_passes(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    on_app = cite(sources, "app.py")

    run, _ = await run_review(
        service, tdd_id, sources, reading("app.py", claims=[claim("Reads orders.", "true", on_app)])
    )

    assert run.state == "succeeded"
    latest = await meridian_store.latest_revision(tdd_id)
    assert latest is not None and latest.saved_by == "engine:meridian"
    assert all(r.completed_at is not None for r in await service.review_requests(tdd_id))
    gate = await service.gate(tdd_id)
    assert gate.can_ratify, gate.reasons
    assert gate.revision_seq == latest.seq
    await service.ratify(tdd_id, revision_seq=latest.seq, actor=operator())


async def test_attach_writes_a_verified_row_with_the_new_block_hash(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    """The owner's entry with no cite is an `evidence-required` gap: the review must claim it
    (owner ruling 2026-11-26). A true claim puts the cite in `evidence`, which clears the gate
    reason, and the next review does not read that cite again."""
    doc_id, _, on_db = await described(service, meridian_store, sources)
    entry = {"entity": "#pool", "kind": "dependency", "description": POOL,
             "as_of": "2026-11-17", "evidence": []}  # fmt: skip
    await add(service, meridian_store, doc_id, DESCRIBE_SECTION, entry)
    assert any("states a fact about today" in r for r in (await service.gate(doc_id)).reasons)
    on_app = cite(sources, "app.py") + "#L1"
    checks = [{"evidence": c, "result": "verified"} for c in (on_app, on_db)]

    run, prompts = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", evidence_checks=checks),  # no claim for the gap
        reading("db.py", evidence_checks=checks, claims=[claim("It connects once", "true", on_db)]),
    )

    assert run.state == "succeeded" and run.attempts == 2
    assert "claim-missing" in prompts[1]
    item = await pool(meridian_store, doc_id)
    assert item["evidence"] == [on_db]
    assert not any("states a fact about today" in r for r in (await service.gate(doc_id)).reasons)
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    [row] = [
        r
        for r in await service.evidence.latest_evidence_checks(doc_id)
        if r.evidence == on_db and r.revision_id == latest.id
    ]
    assert (row.result, row.block_hash, row.run_id) == ("verified", _text_hash(item), run.id)
    assert row.commit_checked == sources["app"][1]

    _, prompts = await run_review(service, doc_id, sources, turn(review()))
    assert TO_READ not in prompts[0]


async def test_true_claim_with_an_unread_file_is_a_repair(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    before = await meridian_store.latest_revision(doc_id)

    run, prompts = await run_review(
        service,
        doc_id,
        sources,
        turn(review(claims=[claim("It connects once", "true", on_db)])),  # db.py not read
        turn(review(claims=[claim("It is never said", "true", on_db)])),  # not in the text
        reading("db.py", claims=[claim("It connects once", "true", on_db)]),
    )

    assert run.state == "succeeded" and run.attempts == 3
    assert "claim-cite" in prompts[1] and "did not read" in prompts[1]
    assert "claim-quote" in prompts[2]
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None and before is not None and latest.seq == before.seq + 1


async def test_false_claim_without_a_finding_is_claim_unraised(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    before = await meridian_store.latest_revision(doc_id)
    finding = {"kind": "finding", "rating": "blocking", "class": "conflict",
               "section": DESCRIBE_SECTION, "item": None, "quote": "It is small",
               "quote_other": None, "note": f"{on_db} sets no pool size."}  # fmt: skip
    false = [claim("It is small", "false", on_db)]

    run, prompts = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", claims=false),
        reading("db.py", claims=false, new_items=[finding]),
    )

    assert run.state == "succeeded" and run.attempts == 2
    assert "claim-unraised" in prompts[1]
    [thread] = [t for t in await service.threads(doc_id) if t.state == "open"]
    assert thread.severity == "blocking"
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None and before is not None and latest.seq == before.seq  # no attach


def false_finding(rating: str, note: str) -> dict[str, Any]:
    return {"kind": "finding", "rating": rating, "class": "conflict",
            "section": DESCRIBE_SECTION, "item": None, "quote": "It is small",
            "quote_other": None, "note": note}  # fmt: skip


async def test_false_claim_needs_a_blocking_finding_that_names_its_cite(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    false = [claim("It is small", "false", on_db)]

    run, prompts = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", claims=false, new_items=[false_finding("advisory", f"{on_db} no.")]),
        reading("db.py", claims=false, new_items=[false_finding("blocking", "No pool size.")]),
        reading("db.py", claims=false, new_items=[false_finding("blocking", f"{on_db} no.")]),
    )

    assert run.state == "succeeded" and run.attempts == 3
    assert "claim-unraised" in prompts[1] and "claim-unraised" in prompts[2]
    [thread] = [t for t in await service.threads(doc_id) if t.state == "open"]
    assert thread.severity == "blocking"


async def test_false_claim_cite_is_checked_as_a_true_one(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    false = [claim("It is small", "false", on_db)]
    finding = [false_finding("blocking", f"{on_db} sets no pool size.")]

    run, prompts = await run_review(
        service,
        doc_id,
        sources,
        turn(review(claims=false, new_items=finding)),  # db.py not read
        reading("db.py", claims=false, new_items=finding),
    )

    assert run.state == "succeeded" and run.attempts == 2
    assert "claim-cite" in prompts[1] and "did not read" in prompts[1]


async def test_a_true_claim_whose_cite_is_in_the_block_is_not_attached_again(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    true = [claim("It connects once", "true", on_db)]
    await run_review(service, doc_id, sources, reading("db.py", claims=true))
    before = await meridian_store.latest_revision(doc_id)

    run, _ = await run_review(service, doc_id, sources, reading("db.py", claims=true))

    assert run.state == "succeeded"
    after = await meridian_store.latest_revision(doc_id)
    assert before is not None and after is not None and after.seq == before.seq


async def test_attaching_a_marker_leaves_the_blocks_other_cites_verified(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, on_app, on_db = await described(service, meridian_store, sources)
    whole = cite(sources, "app.py")  # a cite of its own: the #app entry cites app.py#L1
    entry = {"entity": "#pool", "kind": "dependency", "description": POOL,
             "as_of": "2026-11-17", "evidence": [whole]}  # fmt: skip
    await add(service, meridian_store, doc_id, DESCRIBE_SECTION, entry)
    checks = [{"evidence": c, "result": "verified"} for c in (on_app, on_db, whole)]
    await run_review(service, doc_id, sources, turn(review(evidence_checks=checks)))

    run, _ = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", claims=[claim("It connects once", "true", on_db)]),
    )
    assert run.state == "succeeded"
    assert f"[evidence: {on_db}]" in (await pool(meridian_store, doc_id))["description"]

    _, prompts = await run_review(service, doc_id, sources, turn(review()))
    assert TO_READ not in prompts[0]


async def test_a_rejected_item_on_a_block_that_got_a_cite_is_not_changed(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id, _, on_db = await pooled(service, meridian_store, sources)
    weak = {"kind": "finding", "rating": "advisory", "class": "weak",
            "section": DESCRIBE_SECTION, "item": "#3", "quote": None, "quote_other": None,
            "note": "The pool size is vague."}  # fmt: skip
    await run_review(service, doc_id, sources, turn(review(new_items=[weak])))
    [thread] = await service.threads(doc_id)
    await service.reject_item(thread.id, "It is clear.", operator())

    run, _ = await run_review(
        service,
        doc_id,
        sources,
        reading("db.py", claims=[claim("It connects once", "true", on_db)]),
    )

    assert run.state == "succeeded"
    assert (await meridian_store.latest_revision(doc_id)).saved_by == "engine:meridian"  # type: ignore[union-attr]
    assert thread.id not in await service.changed_blocks(doc_id)
