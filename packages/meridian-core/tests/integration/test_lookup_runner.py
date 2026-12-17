"""The web lookup run against the real scratch store, with the scripted fake engine
(web-lookups §1, §3, §5, §6)."""

import asyncio
from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, payload, prompts_used
from test_revise_runner import change, turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineCapabilities, WebScope
from meridian.application.assistants.lookups import MARKER, fact_line
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.application.ports import RunInProgress
from meridian.domain.docmodel import ReviewItem

FACT = "HealthRoster exports a nightly CSV"
GATED = EngineCapabilities(web_search="gated", fetch_url="gated")
OBSERVED = EngineCapabilities(web_search="observed", fetch_url=None)
SOURCE = {"url": "https://e.com/doc", "quote": "exports a CSV each night"}


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def lookups(service: AuthoringService, fake: FakeEngine, on: bool = True) -> DraftRunner:
    return DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=on))


def result(verdict: str = "confirmed", sources: list[Any] | None = None, **over: Any) -> Any:
    sources = [SOURCE] if sources is None else sources
    return turn({"verdict": verdict, "sources": sources, "note": "Checked.", **over})


async def waiting(service: AuthoringService) -> tuple[UUID, UUID]:
    """A PRD with a waiting suggestion whose reason marks FACT; returns (document, suggestion)."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload(), agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    for request in await service.review_requests(doc.id):
        await service.complete_review(doc.id, request.id, actor=engine())
    block = (await service.document_view(doc.id)).latest_revision
    assert block is not None
    stored = block.content["narrative"]["business-problem"][0]["block_id"]
    reason = f"Name the source. {MARKER} {FACT}. It runs at 02:00."
    revise = {
        "suggestions": [
            {
                "reason": reason,
                "changes": [
                    change("business-problem", "replace", block_id=stored, markdown="Clerks lose orders.")
                ],
            }
        ],
        "review_items": [],
    }  # fmt: skip
    setup = DraftRunner(service, load_declaration(), FakeEngine([turn(revise)]))
    await setup.start_revise(doc.id, "Say who loses orders.")
    await setup.wait_idle()
    (view,) = await service.suggestions(doc.id)
    return doc.id, view.row.id


async def items(service: AuthoringService, doc_id: UUID) -> list[Any]:
    return list((await service.document_view(doc_id)).open_threads)


@pytest.mark.parametrize(
    ("caps", "on", "args", "fact", "match"),
    [
        (GATED, False, {"query": "q"}, FACT, "off"),
        (GATED, True, {"query": "q"}, "It runs at 03:00", "did not mark"),
        (GATED, True, {}, FACT, "needs a query"),
        (GATED, True, {"query": "q", "url": "https://e.com"}, FACT, "not both"),
        (GATED, True, {"query": "  "}, FACT, "needs a query"),
        (OBSERVED, True, {"query": "q"}, FACT, "picks its own"),
        (EngineCapabilities(None, "gated"), True, {"query": "q"}, FACT, "cannot search"),
        (GATED, True, {"url": "ftp://e.com/a"}, FACT, "http"),
        (GATED, True, {"url": "https://"}, FACT, "http"),
        (OBSERVED, True, {"url": "https://e.com"}, FACT, "cannot read"),
    ],
)
async def test_a_wrong_request_is_refused_and_stores_nothing(
    service: AuthoringService, caps: Any, on: bool, args: Any, fact: str, match: str
):
    doc_id, suggestion = await waiting(service)
    fake = FakeEngine([], caps=caps)

    with pytest.raises(ValueError, match=match):
        await lookups(service, fake, on).start_lookup(doc_id, suggestion, fact, **args)

    assert fake.sessions == []
    again = await service.start_run(doc_id, "lookup", None)  # no lock was taken
    assert again.state == "running"


# Intent (MERIDIAN-25): a run refuses to start when a tool that it needs is not allowed. A
# lookup is its one web action, so a lookup with no such tool has nothing to do.
@pytest.mark.parametrize(
    ("args", "tool"),
    [({"query": "q"}, "web_search"), ({"url": "https://e.com/a"}, "fetch_url")],
)
async def test_a_lookup_refuses_when_its_web_tool_is_not_allowed(
    service: AuthoringService, args: Any, tool: str
):
    doc_id, suggestion = await waiting(service)
    fake = FakeEngine([], caps=GATED)
    limits = {"lookup": Limits(allowed_tools=frozenset({"read_items"}))}
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True, limits=limits)
    )
    with pytest.raises(ValueError, match=f"lookup needs the tool {tool}"):
        await runs.start_lookup(doc_id, suggestion, FACT, **args)
    assert fake.sessions == []
    again = await service.start_run(doc_id, "lookup", None)  # no run was started
    assert again.state == "running"


async def test_a_suggestion_that_does_not_wait_is_refused(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    other, _ = await waiting(service)
    drafts = lookups(service, FakeEngine([], caps=GATED))
    with pytest.raises(ValueError, match="not waiting"):
        await drafts.start_lookup(other, suggestion, FACT, query="q")
    await service.reject_suggestion(suggestion, "no", operator())
    with pytest.raises(ValueError, match="not waiting"):
        await drafts.start_lookup(doc_id, suggestion, FACT, query="q")


async def test_a_gated_search_raises_one_item(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    fake = FakeEngine([result()], caps=GATED, web_calls=["roster csv"])
    drafts = lookups(service, fake)

    run = await drafts.start_lookup(doc_id, suggestion, FACT + "  ", query=" roster csv ")
    await drafts.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    assert await prompts_used(service, run.id) == {"ste.md", "lookup-system.md"}
    assert (run.verb, fake.verbs, fake.webs) == (
        "lookup",
        ["lookup"],
        [WebScope("search", "roster csv")],
    )
    (item,) = await items(service, doc_id)
    assert (item.kind, item.severity) == ("confirmation", "advisory")
    (msg,) = [m for m in await service.thread_messages(doc_id) if m.thread_id == item.id]
    assert msg.author == engine().as_str()
    assert fact_line(FACT) in msg.body.splitlines()
    assert "https://e.com/doc 'exports a CSV each night'" in msg.body
    assert "Queries and URLs used: roster csv" in msg.body
    (prompt,) = fake.sessions[0][3].prompts
    assert FACT in prompt and "roster csv" in prompt and prompt.endswith("a short note.")


async def test_an_observed_search_lists_every_call_also_when_not_found(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    fake = FakeEngine([result("not_found", [])], caps=OBSERVED, web_calls=["q1", "https://e.com"])
    drafts = lookups(service, fake)

    await drafts.start_lookup(doc_id, suggestion, FACT)
    await drafts.wait_idle()

    assert fake.webs == [WebScope("search", FACT)]
    (msg,) = await service.thread_messages(doc_id)
    assert "Queries and URLs used: q1; https://e.com" in msg.body


async def test_contradicted_raises_a_blocking_conflict(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    drafts = lookups(service, FakeEngine([result("contradicted")], caps=GATED))
    await drafts.start_lookup(doc_id, suggestion, FACT, query="q")
    await drafts.wait_idle()
    (item,) = await items(service, doc_id)
    assert (item.kind, item.class_, item.severity) == ("finding", "conflict", "blocking")


async def test_four_sources_fail_the_attempt_and_store_nothing(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    fake = FakeEngine([result(sources=[SOURCE] * 4)] * 3, caps=GATED)
    drafts = lookups(service, fake)

    run = await drafts.start_lookup(doc_id, suggestion, FACT, query="q")
    await drafts.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("failed", 3)
    assert await items(service, doc_id) == []
    assert "more than 3" in fake.sessions[0][3].prompts[1]


async def test_a_url_lookup_replies_on_the_earlier_item(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    first = lookups(service, FakeEngine([result("not_found", [])], caps=GATED))
    await first.start_lookup(doc_id, suggestion, FACT, query="q")
    await first.wait_idle()
    (item,) = await items(service, doc_id)

    fake = FakeEngine([result()], caps=GATED)
    drafts = lookups(service, fake)
    await drafts.start_lookup(doc_id, suggestion, FACT, url="https://e.com/doc")
    await drafts.wait_idle()

    assert fake.webs == [WebScope("url", "https://e.com/doc")]
    assert [t.id for t in await items(service, doc_id)] == [item.id]
    last = [m for m in await service.thread_messages(doc_id) if m.thread_id == item.id][-1]
    assert last.author == engine().as_str() and last.body.startswith("Confirmed")


async def test_a_contradicting_url_lookup_replies_and_raises_a_finding(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    first = lookups(service, FakeEngine([result()], caps=GATED))
    await first.start_lookup(doc_id, suggestion, FACT, query="q")
    await first.wait_idle()

    drafts = lookups(service, FakeEngine([result("contradicted")], caps=GATED))
    await drafts.start_lookup(doc_id, suggestion, FACT, url="https://e.com/doc")
    await drafts.wait_idle()

    assert sorted((t.kind, t.class_) for t in await items(service, doc_id)) == [
        ("confirmation", None),
        ("finding", "conflict"),
    ]


async def test_a_second_lookup_while_one_runs_is_refused(service: AuthoringService):
    doc_id, suggestion = await waiting(service)
    gate = asyncio.Event()  # the first run holds its turn: no race with the second start
    drafts = lookups(service, FakeEngine([result()], gate=gate, caps=GATED))
    await drafts.start_lookup(doc_id, suggestion, FACT, query="q")
    with pytest.raises(RunInProgress):
        await drafts.start_lookup(doc_id, suggestion, FACT, query="q")
    gate.set()
    await drafts.wait_idle()


async def test_raise_items_and_reply_pass_the_run_lock_only_for_their_own_run(
    service: AuthoringService,
):
    doc_id, _ = await waiting(service)
    (thread, *_) = await service.threads(doc_id) or [None]
    if thread is None:
        await service.raise_items(
            doc_id,
            [
                ReviewItem(
                    kind="question",
                    rating="advisory",
                    section="business-problem",
                    item=None,
                    note="Which?",
                )
            ],
            agent(),
        )
        (thread, *_) = await service.threads(doc_id)
    run = await service.start_run(doc_id, "lookup", None)
    note = [
        ReviewItem(
            kind="question", rating="advisory", section="business-problem", item=None, note="Who?"
        )
    ]

    with pytest.raises(RunInProgress):
        await service.raise_items(doc_id, note, engine())
    with pytest.raises(RunInProgress):
        await service.reply(thread.id, "A reply.", engine())
    await service.raise_items(doc_id, note, engine(), run_id=run.id)
    await service.reply(thread.id, "A reply.", engine(), run_id=run.id)
