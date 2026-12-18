"""The consistency pass before a low-level review (consistency-pass §4.1, §4.2, §4.4): when
blocks changed since the latest succeeded review, one model pass lists the blocks that the
changes made stale, then the review starts."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from test_answer_slice import answered, replace
from test_builder_pass import built, first_review, reviewed, runs_by_verb
from test_coordinator import FakeClose
from test_design_runner import detailing
from test_draft_runner import FakeEngine, FakeSession
from test_low_level_sources import low
from test_review_coherence import answers
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

RISK = {"risk": "Queue lag.", "mitigation": "Alert."}


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def second_review(
    service: AuthoringService, store: MeridianStore, *script: Any, **runner: Any
) -> tuple[UUID, FakeEngine, Any]:
    """A low-level TDD after its first review, one Risks item added, and Review again with
    `script`: (document id, engine, the started run)."""
    doc_id, _, _ = await first_review(service, store, built(), reviewed())
    await add(service, store, doc_id, "risks", RISK)
    await service.request_review(doc_id, operator())
    fake = FakeEngine(list(script))
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(**runner))
    chains = RunCoordinator(runs)
    started = await chains.start_review(doc_id)
    await chains.wait_idle()
    return doc_id, fake, started


async def test_a_second_review_with_changes_runs_the_pass_first(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, started = await second_review(
        service, meridian_store, turn({"records": "NONE"}), reviewed()
    )

    assert started.verb == "consistency"
    assert fake.verbs == ["consistency", "review"]
    done = await runs_by_verb(service, doc_id)
    assert done["consistency"].state == "succeeded" and done["review"].state == "succeeded"
    usage = done["consistency"].usage["consistency"]
    assert {k: usage[k] for k in ("stale", "changed", "parent_changed")} == {
        "stale": [],
        "changed": 1,
        "parent_changed": 0,
    }
    assert usage["parent_revision"]  # the parent revision checked against (§7.3)
    assert fake.sessions[0][3].tools == ()  # no sources, no web
    assert fake.webs[0] is None


async def test_the_pass_sees_the_changes_and_the_labels(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, fake, _ = await second_review(service, meridian_store, turn({"records": "NONE"}), reviewed())

    prompt = fake.sessions[0][3].prompts[0]
    assert "risks: Queue lag.\nbefore: added\nafter: {" in prompt  # the change, by its label
    assert '"mitigation": "Alert."' in prompt
    assert "\nrisks: Queue lag.\n" in prompt.split("risks: Queue lag.\nbefore:")[1]  # labels


async def test_no_change_since_the_review_runs_no_pass(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, _ = await first_review(service, meridian_store, built(), reviewed())
    await service.request_review(doc_id, operator(), full=True)
    fake = FakeEngine([reviewed()])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    started = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert started.verb == "review" and fake.verbs == ["review"]


async def test_the_switch_off_runs_no_pass(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, fake, started = await second_review(
        service, meridian_store, reviewed(), consistency_pass=False
    )

    assert started.verb == "review" and fake.verbs == ["review"]


async def test_a_tdd_runs_the_pass_first_too(
    service: AuthoringService, meridian_store: MeridianStore
):
    """§8 (MERIDIAN-109): trial 7's TDD had about nine re-checks and no pass."""
    tdd_id = await detailing(service, meridian_store)
    await service.request_review(tdd_id, operator())
    first = DraftRunner(
        service, load_declaration(), FakeEngine([turn(review(coherence=answers()))])
    )
    first_chains = RunCoordinator(first)
    await first_chains.start_review(tdd_id)
    await first_chains.wait_idle()
    await add(service, meridian_store, tdd_id, "risks", RISK)
    await service.request_review(tdd_id, operator())
    fake = FakeEngine([turn({"records": "NONE"}), turn(review(coherence=answers()))])
    runs = DraftRunner(service, load_declaration(), fake)
    runs_chains = RunCoordinator(runs)

    started = await runs_chains.start_review(tdd_id)
    await runs_chains.wait_idle()

    assert started.verb == "consistency" and fake.verbs == ["consistency", "review"]
    done = await runs_by_verb(service, tdd_id)
    assert done["consistency"].state == "succeeded" and done["review"].state == "succeeded"
    assert done["consistency"].usage["consistency"]["changed"] == 1
    assert "a TDD or a low-level TDD" in fake.sessions[0][1]  # the system prompt


async def test_a_failed_pass_still_starts_the_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, _ = await second_review(
        service, meridian_store, turn(None), turn(None), turn(None), reviewed()
    )

    done = await runs_by_verb(service, doc_id)
    assert done["consistency"].state == "failed"
    assert done["review"].state == "succeeded"
    assert fake.verbs == ["consistency", "review"]


async def test_a_bad_label_gets_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, _ = await second_review(
        service,
        meridian_store,
        turn({"records": "BLOCK: Nothing\nTEXT: x\nWHY: y"}),
        turn({"records": "NONE"}),
        reviewed(),
    )

    done = await runs_by_verb(service, doc_id)
    assert done["consistency"].state == "succeeded" and done["consistency"].attempts == 2
    assert "consistency-format" in fake.sessions[0][3].prompts[1]


# The fix run and the review after its Accept (consistency-pass §4.3, §4.4, §4.5).

OLD = {"risk": "Disk full.", "mitigation": "Page."}
STALE = turn({"records": "BLOCK: risks: Disk full.\nTEXT: Page.\nWHY: The queue lags first."})
QUESTION = {"kind": "question", "rating": "advisory", "section": "risks", "item": None,
            "note": "Which queue?", "class": None}  # fmt: skip


def fixed(*changes: dict[str, Any], items: list[dict[str, Any]] | None = None) -> Any:
    """A fix turn: one suggestion with `changes`, and the review items `items`."""
    return turn(
        {
            "suggestions": [{"reason": "It agrees now.", "changes": list(changes)}],
            "review_items": items or [],
        }
    )


def replacing(block: str) -> dict[str, Any]:
    return {"section": "risks", "action": "replace", "block_id": block, "after": None,
            "item": {"risk": "Disk full.", "mitigation": "Page on queue lag."}}  # fmt: skip


async def stale_round(
    service: AuthoringService, store: MeridianStore, script: Callable[[str], list[Any]]
) -> tuple[UUID, FakeEngine, DraftRunner, str]:
    """A low-level TDD with the Risks item OLD at its first review, then RISK added, and
    Review again with `script(OLD's block id)`: (document id, engine, runner, the block id)."""
    doc_id = await low(service, store)
    await add(service, store, doc_id, "risks", OLD)
    await service.request_review(doc_id, operator())
    first = DraftRunner(service, load_declaration(), FakeEngine([built(), reviewed()]))
    first_chains = RunCoordinator(first)
    await first_chains.start_review(doc_id)
    await first_chains.wait_idle()
    content = (await store.latest_revision(doc_id)).content  # type: ignore[union-attr]
    block = str(content["structured"]["risks"][0]["block_id"])
    await add(service, store, doc_id, "risks", RISK)
    await service.request_review(doc_id, operator())
    fake = FakeEngine(script(block))
    runs = DraftRunner(service, load_declaration(), fake)
    runs_chains = RunCoordinator(runs)
    await runs_chains.start_review(doc_id)
    await runs_chains.wait_idle()
    return doc_id, fake, runs, block


async def waiting(service: AuthoringService, doc_id: UUID) -> UUID:
    [view] = [v for v in await service.suggestions(doc_id) if v.row.state == "waiting"]
    return view.row.id


async def test_stale_blocks_start_a_fix_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, _, block = await stale_round(
        service, meridian_store, lambda b: [STALE, fixed(replacing(b))]
    )

    done = await runs_by_verb(service, doc_id)
    fix = done["revise"]
    assert (fix.state, fix.item_id) == ("succeeded", None)
    assert done["consistency"].usage["consistency"]["stale"] == ["risks: Disk full."]
    assert fix.usage["consistency_fix"] == {
        "blocks": [block],
        "pass_run": str(done["consistency"].id),
    }
    note = fake.sessions[1][3].prompts[0]
    assert "Change only these blocks." in note
    assert (
        f"BLOCK: risks: Disk full. (mdid:{block})\nTEXT: Page.\nWHY: The queue lags first." in note
    )
    [view] = await service.suggestions(doc_id)
    assert view.row.run_id == fix.id and view.row.changes[0]["action"] == "replace"
    assert all(  # no review yet
        r.started_at < done["consistency"].started_at
        for r in await service.runs_for(doc_id)
        if r.verb == "review"
    )
    assert [r.completed_at for r in await service.review_requests(doc_id)][-1] is None


async def test_the_fix_may_not_insert_or_change_another_block(
    service: AuthoringService, meridian_store: MeridianStore
):
    insert = {"section": "risks", "action": "insert", "block_id": None, "after": None,
              "item": {"risk": "Disk slow.", "mitigation": "Page."}}  # fmt: skip
    doc_id, fake, _, _ = await stale_round(
        service,
        meridian_store,
        lambda b: [STALE, fixed({**insert, "after": b}), fixed(replacing(b))],
    )

    fix = (await runs_by_verb(service, doc_id))["revise"]
    assert (fix.state, fix.attempts) == ("succeeded", 2)
    assert "consistency-outside" in fake.sessions[1][3].prompts[1]


async def test_the_fix_raises_no_item(service: AuthoringService, meridian_store: MeridianStore):
    doc_id, fake, _, _ = await stale_round(
        service,
        meridian_store,
        lambda b: [STALE, fixed(replacing(b), items=[QUESTION]), fixed(replacing(b))],
    )

    assert (await runs_by_verb(service, doc_id))["revise"].attempts == 2
    assert "consistency-item" in fake.sessions[1][3].prompts[1]


async def test_the_fix_makes_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    def two(block: str) -> Any:
        out = fixed(replacing(block))
        out.structured_output["suggestions"] *= 2
        return out

    doc_id, fake, _, _ = await stale_round(
        service, meridian_store, lambda b: [STALE, two(b), fixed(replacing(b))]
    )

    fix = (await runs_by_verb(service, doc_id))["revise"]
    assert (fix.state, fix.attempts) == ("succeeded", 2)
    assert "consistency-one-suggestion" in fake.sessions[1][3].prompts[1]


async def test_accepting_the_fix_starts_the_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, runs, _ = await stale_round(
        service, meridian_store, lambda b: [STALE, fixed(replacing(b)), turn(review())]
    )  # a narrow review: the open requests are of saves
    chains = RunCoordinator(runs)
    suggestion = await waiting(service, doc_id)
    await service.accept_suggestion(suggestion, operator())

    run = await chains.review_after_fix(suggestion)
    await chains.wait_idle()

    assert run is not None and run.verb == "review"
    assert (await service.get_run(run.id)).state == "succeeded"
    assert fake.verbs == ["consistency", "revise", "review"]


async def test_review_after_fix_starts_on_the_current_runner(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The review after the owner's Accept starts on the runner current at the Accept."""
    doc_id, old, runs, _ = await stale_round(
        service, meridian_store, lambda b: [STALE, fixed(replacing(b))]
    )
    suggestion = await waiting(service, doc_id)
    await service.accept_suggestion(suggestion, operator())
    chains = RunCoordinator(runs)
    new = FakeEngine([turn(review())])
    chains.swap(DraftRunner(service, load_declaration(), new), FakeClose())

    run = await chains.review_after_fix(suggestion)
    await chains.wait_idle()

    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    assert old.verbs == ["consistency", "revise"] and new.verbs == ["review"]


async def test_a_tdd_pass_that_names_a_block_starts_a_fix_and_its_accept_the_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    """§8: the TDD's fix path (its own verb, its sources, its gates) as for a low-level TDD."""
    tdd_id = await detailing(service, meridian_store)
    await add(service, meridian_store, tdd_id, "risks", OLD)
    await service.request_review(tdd_id, operator())
    first = DraftRunner(
        service, load_declaration(), FakeEngine([turn(review(coherence=answers()))])
    )
    first_chains = RunCoordinator(first)
    await first_chains.start_review(tdd_id)
    await first_chains.wait_idle()
    content = (await meridian_store.latest_revision(tdd_id)).content  # type: ignore[union-attr]
    block = str(
        next(e for e in content["structured"]["risks"] if e["risk"] == "Disk full.")["block_id"]
    )
    await add(service, meridian_store, tdd_id, "risks", RISK)
    await service.request_review(tdd_id, operator())
    fake = FakeEngine([STALE, fixed(replacing(block)), turn(review())])  # a narrow review
    runs = DraftRunner(service, load_declaration(), fake)
    runs_chains = RunCoordinator(runs)
    await runs_chains.start_review(tdd_id)
    await runs_chains.wait_idle()

    done = await runs_by_verb(service, tdd_id)
    fix = done["revise"]
    assert fix.state == "succeeded"
    assert fix.usage["consistency_fix"]["blocks"] == [block]
    suggestion = await waiting(service, tdd_id)
    await service.accept_suggestion(suggestion, operator())
    run = await runs_chains.review_after_fix(suggestion)
    await runs_chains.wait_idle()
    assert run is not None
    after = await service.get_run(run.id)
    assert after.state == "succeeded", (after.reason, fake.verbs)
    assert fake.verbs == ["consistency", "revise", "review"]


async def test_review_while_the_fix_waits_runs_the_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, runs, _ = await stale_round(
        service, meridian_store, lambda b: [STALE, fixed(replacing(b)), turn(review())]
    )
    chains = RunCoordinator(runs)

    started = await chains.start_review(doc_id)
    await chains.wait_idle()
    suggestion = await waiting(service, doc_id)
    await service.accept_suggestion(suggestion, operator())

    assert started.verb == "review"
    assert (await service.get_run(started.id)).state == "succeeded"
    assert await chains.review_after_fix(suggestion) is None
    assert fake.verbs == ["consistency", "revise", "review"]


async def test_accepting_an_answer_suggestion_starts_no_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, item_id, blocks = await answered(service, meridian_store, "Use the short brief.")
    fake = FakeEngine([replace(blocks[min(blocks)])])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)
    await runs.start_answer(item_id)
    await chains.wait_idle()
    suggestion = await waiting(service, doc_id)
    await service.accept_suggestion(suggestion, operator())

    assert await chains.review_after_fix(suggestion) is None
    assert fake.verbs == ["revise"]


PARENT_RISK = {"risk": "Parent queue lag.", "mitigation": "Parent alert."}


async def parent_changed(
    service: AuthoringService, store: MeridianStore, *, ratify_parent: bool = True
) -> tuple[UUID, UUID]:
    """A low-level TDD after its first review, and one Risks item added to its TDD (ratified
    again unless `ratify_parent` is false): (child id, TDD id)."""
    doc_id, _, _ = await first_review(service, store, built(), reviewed())
    tdd_id = (await service.document_view(doc_id)).document.parent_id
    assert tdd_id is not None
    await add(service, store, tdd_id, "risks", PARENT_RISK)
    if ratify_parent:
        await ratify(service, store, tdd_id)
    return doc_id, tdd_id


async def test_a_parent_change_alone_runs_the_pass_with_the_parent_s_changes(
    service: AuthoringService, meridian_store: MeridianStore
):
    """MERIDIAN-90 (consistency-pass §7): the child's pass also reads the parent's changes."""
    doc_id, tdd_id = await parent_changed(service, meridian_store)
    await service.request_review(doc_id, operator())
    fake = FakeEngine([turn({"records": "NONE"}), reviewed()])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)
    started = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert started.verb == "consistency" and fake.verbs == ["consistency", "review"]
    prompt = fake.sessions[0][3].prompts[0]
    parent_part = prompt.split("The parent's changes")[1]
    assert "Parent queue lag." in parent_part
    assert "parent: risks: Parent queue lag." in parent_part  # never a label of the child
    done = (await runs_by_verb(service, doc_id))["consistency"]
    ratified = await service.latest_ratification(tdd_id)
    assert ratified is not None
    assert done.usage["consistency"] == {
        "stale": [],
        "changed": 0,
        "parent_changed": 1,
        "parent_revision": str(ratified.revision_id),
    }


async def test_the_same_parent_change_is_not_sent_twice(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _ = await parent_changed(service, meridian_store)
    await service.request_review(doc_id, operator())
    runs = DraftRunner(
        service, load_declaration(), FakeEngine([turn({"records": "NONE"}), reviewed()])
    )
    runs_chains = RunCoordinator(runs)
    await runs_chains.start_review(doc_id)
    await runs_chains.wait_idle()
    await service.request_review(doc_id, operator(), full=True)
    fake = FakeEngine([reviewed()])
    second = DraftRunner(service, load_declaration(), fake)
    second_chains = RunCoordinator(second)
    again = await second_chains.start_review(doc_id)
    await second_chains.wait_idle()
    assert again.verb == "review" and fake.verbs == ["review"]


async def test_a_draft_parent_gives_no_parent_part(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A parent that is draft has no ratified revision to check against: no pass for it,
    although its ratified revision differs from the one the child was made from."""
    doc_id, tdd_id = await parent_changed(service, meridian_store)  # ratified again: P1 -> P2
    await add(service, meridian_store, tdd_id, "risks", {"risk": "Later.", "mitigation": "Later."})
    await service.request_review(doc_id, operator(), full=True)
    fake = FakeEngine([reviewed()])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)
    started = await chains.start_review(doc_id)
    await chains.wait_idle()
    assert started.verb == "review" and fake.verbs == ["review"]


async def test_a_parent_label_in_a_record_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The pass names only blocks of the child; a parent label gets a repair turn."""
    doc_id, _ = await parent_changed(service, meridian_store)
    await service.request_review(doc_id, operator())
    parent_record = "BLOCK: parent: risks: Parent queue lag.\nTEXT: lag\nWHY: it changed"
    fake = FakeEngine([turn({"records": parent_record}), turn({"records": "NONE"}), reviewed()])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    done = (await runs_by_verb(service, doc_id))["consistency"]
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert "consistency-format" in fake.sessions[0][3].prompts[1]


async def test_the_fix_may_not_replace_a_block_that_the_note_does_not_name(
    service: AuthoringService, meridian_store: MeridianStore
):
    other: list[str] = []  # the block of RISK, which the pass did not name

    def script(block: str) -> list[Any]:
        async def outside(_: FakeSession) -> Any:
            docs = await service.list_documents()
            [low_id] = [d.id for d in docs if d.doc_type == "low-level-tdd"]
            view = await service.document_view(low_id)
            risks = view.latest_revision.content["structured"]["risks"]  # type: ignore[union-attr]
            other.extend(r["block_id"] for r in risks if r["block_id"] != block)
            return fixed(replacing(other[0]))

        return [STALE, outside, fixed(replacing(block))]

    doc_id, fake, _, _ = await stale_round(service, meridian_store, script)

    assert (await runs_by_verb(service, doc_id))["revise"].attempts == 2
    assert (
        "consistency-outside — risks/-/- — change only the blocks the note names:"
        f" {other[0]} is not one of them" in fake.sessions[1][3].prompts[1]
    )


async def test_the_findings_of_a_fix_keep_their_order(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The count of suggestions first, then each change, then the items."""

    def wrong(block: str) -> Any:
        insert = {**replacing(block), "action": "insert", "block_id": None, "after": block}
        out = fixed(insert, items=[QUESTION])
        out.structured_output["suggestions"] *= 2
        return out

    _, fake, _, _ = await stale_round(
        service, meridian_store, lambda b: [STALE, wrong(b), fixed(replacing(b))]
    )

    repair = fake.sessions[1][3].prompts[1]
    codes = ("consistency-one-suggestion — ", "consistency-outside — ", "consistency-item — ")
    places = [repair.index(code) for code in codes]
    assert places == sorted(places), repair
