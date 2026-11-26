"""The size rule in the first prompt of a revise run and a review (design-review-loop §1):
over `prompt_chars`, code drops the messages of closed items, then the grandparents, then the
parent to outline lines; the document is never reduced."""

import logging
from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, nothing
from test_low_level_design_runner import low_level
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import runner as runner_module
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

LONG = "Closed note. " + "x" * 3000
SECOND = "Second closed message."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def setup(service: AuthoringService, store: MeridianStore) -> UUID:
    """A low-level TDD (parent: TDD; grandparents: FRD, PRD) with one closed item of two
    messages, the first one long."""
    _, low_id = await low_level(service, store)
    await add(service, store, low_id, "design-decisions",
              {"question": "Which queue?", "state": "pending", "alternatives": "Alternatives."})  # fmt: skip
    latest = await store.latest_revision(low_id)
    assert latest is not None
    [item] = latest.content["structured"]["design-decisions"]
    thread = await service.comment(low_id, str(item["block_id"]), LONG, operator())
    await service.reply(thread.id, SECOND, operator())
    await service.close_comment(thread.id, operator())
    await service.request_review(low_id, operator())
    return low_id


VERBS = pytest.mark.parametrize("verb", ["revise", "review"])
GRANDPARENT = "feature: FEAT-ACME-01"  # a field of the FRD, which the document does not name
PARENT = "rationale: Managed."  # a field of the TDD, which the document does not name
DOCUMENT = "Alternatives."  # a line of the document itself


class Prompt(str):
    """A first prompt; `.parts` is the length of the parts that `fit` weighed (the prompt
    without its fixed template text)."""

    parts: int


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The total length of the texts that `fit` returned, per call."""
    sizes: list[int] = []
    real = runner_module.fit

    def fit(parts: Any, budget: int | None) -> Any:
        texts, ok = real(parts, budget)
        sizes.append(sum(map(len, texts)))
        return texts, ok

    monkeypatch.setattr(runner_module, "fit", fit)
    return sizes


async def first_prompt(
    service: AuthoringService, low_id: UUID, verb: str, prompt_chars: int | None, spy: list[int]
) -> Prompt:
    fake = FakeEngine([nothing()] * 3)
    runs = DraftRunner(service, load_declaration(), fake, prompt_chars=prompt_chars)
    if verb == "review":
        await runs.start_review(low_id)
    else:
        await runs.start_revise(low_id, "Change it.")
    await runs.wait_idle()
    prompt = Prompt(fake.sessions[0][3].prompts[0])
    prompt.parts = spy[-1]
    return prompt


@VERBS
async def test_a_prompt_that_fits_is_unchanged(
    service: AuthoringService, meridian_store: MeridianStore, spy: list[int], verb: str
):
    low_id = await setup(service, meridian_store)
    whole = await first_prompt(service, low_id, verb, None, spy)
    assert await first_prompt(service, low_id, verb, whole.parts, spy) == whole
    assert await first_prompt(service, low_id, verb, 300_000, spy) == whole
    assert LONG in whole and SECOND in whole and GRANDPARENT in whole and PARENT in whole


@VERBS
async def test_closed_item_messages_go_first(
    service: AuthoringService, meridian_store: MeridianStore, spy: list[int], verb: str
):
    low_id = await setup(service, meridian_store)
    whole = await first_prompt(service, low_id, verb, None, spy)
    prompt = await first_prompt(service, low_id, verb, whole.parts - 1, spy)
    assert LONG[:200] in prompt and LONG[:201] not in prompt  # the first message, cut
    assert SECOND not in prompt
    assert '"state": "addressed"' in prompt  # the item keeps id, state and block
    assert GRANDPARENT in prompt and PARENT in prompt and DOCUMENT in prompt


@VERBS
async def test_grandparents_then_parent_go_to_outline(
    service: AuthoringService, meridian_store: MeridianStore, spy: list[int], verb: str
):
    low_id = await setup(service, meridian_store)
    whole = await first_prompt(service, low_id, verb, None, spy)
    short = await first_prompt(service, low_id, verb, whole.parts - 1, spy)
    grandparents = await first_prompt(service, low_id, verb, short.parts - 1, spy)
    assert GRANDPARENT not in grandparents and PARENT in grandparents
    assert "- id: REQ-ACME-001; statement: It does 1.…" in grandparents  # an outline line
    both = await first_prompt(service, low_id, verb, grandparents.parts - 1, spy)  # the PRD
    assert PARENT in both and "- id: REQ-ACME-001; statement: It does 1.…" in both
    parent = await first_prompt(service, low_id, verb, both.parts - 1, spy)
    assert PARENT not in parent and DOCUMENT in parent  # the document is never reduced
    assert LONG[:201] not in parent and SECOND not in parent


@VERBS
async def test_over_budget_logs_a_warning_and_runs(
    service: AuthoringService,
    meridian_store: MeridianStore,
    caplog: pytest.LogCaptureFixture,
    spy: list[int],
    verb: str,
):
    low_id = await setup(service, meridian_store)
    with caplog.at_level(logging.WARNING):
        prompt = await first_prompt(service, low_id, verb, 10, spy)
    assert DOCUMENT in prompt  # the run went on
    assert [r for r in caplog.records if r.levelno == logging.WARNING and "budget" in r.message]
