"""The consistency pass before a low-level review (consistency-pass §4.1, §4.2, §4.4): when
blocks changed since the latest succeeded review, one model pass lists the blocks that the
changes made stale, then the review starts."""

from typing import Any
from uuid import UUID

import pytest
from test_builder_pass import built, first_review, reviewed, runs_by_verb
from test_design_runner import detailing
from test_draft_runner import FakeEngine
from test_review_coherence import answers
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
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
    runs = DraftRunner(service, load_declaration(), fake, **runner)
    started = await runs.start_review(doc_id)
    await runs.wait_idle()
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
    assert done["consistency"].usage["consistency"] == {"stale": [], "changed": 1}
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

    started = await runs.start_review(doc_id)
    await runs.wait_idle()

    assert started.verb == "review" and fake.verbs == ["review"]


async def test_the_switch_off_runs_no_pass(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, fake, started = await second_review(
        service, meridian_store, reviewed(), consistency_pass=False
    )

    assert started.verb == "review" and fake.verbs == ["review"]


async def test_a_tdd_runs_no_pass(service: AuthoringService, meridian_store: MeridianStore):
    tdd_id = await detailing(service, meridian_store)
    await service.request_review(tdd_id, operator())
    first = DraftRunner(
        service, load_declaration(), FakeEngine([turn(review(coherence=answers()))])
    )
    await first.start_review(tdd_id)
    await first.wait_idle()
    await add(service, meridian_store, tdd_id, "risks", RISK)
    await service.request_review(tdd_id, operator())
    fake = FakeEngine([turn(review(coherence=answers()))])
    runs = DraftRunner(service, load_declaration(), fake)

    started = await runs.start_review(tdd_id)
    await runs.wait_idle()

    assert started.verb == "review" and fake.verbs == ["review"]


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
