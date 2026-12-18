"""The options run against the real scratch store, with the scripted fake engine (TDD
slice 2, Task 3): the note, the scope check and the choice check through the repair loop,
and the no-current-architecture finding."""

from uuid import UUID

import pytest
from test_describe_runner import tdd
from test_draft_runner import FakeEngine, prompts_used
from test_frd import change
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.engine import EngineCapabilities, EngineTurn
from meridian.application.assistants.prompts import options_note
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

GATED = EngineCapabilities(web_search="gated", fetch_url="gated")
OPTIONS = "solution-options"
NO_CURRENT = "No current architecture: the options do not know the current system."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def fields(name: str, state: str = "candidate") -> dict[str, object]:
    return {
        "name": name,
        "summary": f"{name} in one line.",
        "components": "search-api",
        "decisions": "Postgres full text.",
        "nfr_fit": "Meets the latency NFR.",
        "risks": "Index size.",
        "current_cost": "None: no current architecture.",
        "state": state,
    }


def option(label: str, state: str = "candidate") -> dict[str, object]:
    return change(OPTIONS, {"label": label, **fields(f"Option {label}", state)})


def answer(*changes: dict[str, object]) -> EngineTurn:
    return turn(
        {
            "suggestions": [{"reason": "Three options.", "changes": list(changes)}],
            "review_items": [],
        }
    )


THREE = answer(option("A"), option("B"), option("C"))


async def add(service: AuthoringService, store: MeridianStore, doc_id: UUID, section: str,
              item: dict[str, object]) -> None:  # fmt: skip
    seq = (await store.latest_revision(doc_id)).seq  # type: ignore[union-attr]
    await service.add_item(doc_id, section, item, base_seq=seq, actor=operator())


async def options_run(
    service: AuthoringService, doc_id: UUID, *script: EngineTurn
) -> tuple[FakeEngine, object]:
    fake = FakeEngine(list(script))
    runs = DraftRunner(service, load_declaration(), fake)
    await service.research.skip_research(doc_id, "Not what this test checks.", operator())
    run = await runs.start_options(doc_id)
    await runs.wait_idle()
    return fake, await service.get_run(run.id)


def test_options_note_holds_the_rules_and_no_prd():
    note = options_note()
    assert "# The product (PRD)" not in note and "$" not in note
    assert "The PRD is in the prompt after the FRD" in note
    for words in (
        "2 or 3 approaches",
        "candidate",
        "a module in the existing gateway, same database",
        "a new search service that owns its table, fed by a queue",
        "a managed search product with a thin adapter",
        'ask or decide as the section "Ask or decide"',  # the question rule: revise-system.md
    ):
        assert words in " ".join(note.split())


async def test_options_run_sends_the_prd_and_suggests_the_options(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    fake, run = await options_run(service, doc_id, THREE)
    assert (run.verb, run.state, run.attempts) == ("options", "succeeded", 1)  # type: ignore[attr-defined]
    used = await prompts_used(service, run.id)  # type: ignore[attr-defined]
    assert {"ste.md", "revise-system.md", "revise.md", "options.md"} <= used
    ((_, _, _, session),) = fake.sessions
    assert "# The product (PRD)" not in session.prompts[0]
    prd = session.prompts[0].split("## The PRD, the parent's parent")[1]
    assert "Orders get lost." in prd and "mdid:" in prd  # the whole PRD, with its markers
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    assert [c["section"] for c in waiting.row.changes] == [OPTIONS] * 3


async def test_options_outside_the_choice_section_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    outside = change("components", {"label": "X", "name": "x", "op": "add", "responsibility": "y"})
    fake, run = await options_run(
        service, doc_id, answer(option("A"), option("B"), option("C"), outside), THREE
    )
    assert (run.state, run.attempts) == ("succeeded", 2)  # type: ignore[attr-defined]
    ((_, _, _, session),) = fake.sessions
    assert (
        "options-scope — components/-/- — an options run changes only Solution Options"
        " and Open Questions" in session.prompts[1]
    )


async def test_two_chosen_in_the_output_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    fake, run = await options_run(
        service, doc_id, answer(option("A", "chosen"), option("B", "chosen")), THREE
    )
    assert (run.state, run.attempts) == ("succeeded", 2)  # type: ignore[attr-defined]
    ((_, _, _, session),) = fake.sessions
    assert "choice-many" in session.prompts[1]


async def test_no_current_architecture_adds_the_verbatim_finding(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    _, run = await options_run(service, doc_id, THREE)
    assert run.state == "succeeded"  # type: ignore[attr-defined]
    [thread] = await service.threads(doc_id)
    assert (thread.kind, thread.class_, thread.severity) == ("finding", "missing", "advisory")
    header = (await meridian_store.latest_revision(doc_id)).content["section_headers"]  # type: ignore[union-attr]
    assert thread.block_id == header[OPTIONS]
    [message] = await service.thread_messages(doc_id)
    assert message.body == NO_CURRENT


async def test_with_current_architecture_no_finding(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    entry = {"entity": "#app", "kind": "component", "description": "A service.", "as_of": "x",
             "evidence": ["github.com/acme/shop@4f2a91c:app/main.py"]}  # fmt: skip
    await add(service, meridian_store, doc_id, DESCRIBE_SECTION, entry)
    _, run = await options_run(service, doc_id, THREE)
    assert run.state == "succeeded"  # type: ignore[attr-defined]
    assert await service.threads(doc_id) == []


async def test_start_options_refuses_a_prd_and_a_chosen_section(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    prd_id = (await service.document_view((await service.document_view(doc_id)).document.parent_id)).document.parent_id  # type: ignore[arg-type]  # fmt: skip
    runs = DraftRunner(service, load_declaration(), FakeEngine([]))
    with pytest.raises(
        ValueError, match="^Only a document with a choice section can have options$"
    ):
        await runs.start_options(prd_id)  # type: ignore[arg-type]
    await add(service, meridian_store, doc_id, OPTIONS, fields("B", "chosen"))
    with pytest.raises(
        ValueError, match="^Solution Options has a chosen item; options are closed$"
    ):
        await runs.start_options(doc_id)
    assert await service.runs_for(doc_id) == []


async def test_an_open_question_with_its_question_item_needs_no_repair(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    question = change("open-questions", {"question": "Which queue?", "class": "DEFERRABLE"})
    item = {"kind": "question", "rating": "advisory", "class": None,
            "section": "open-questions", "item": None, "note": "Which queue do we run?"}  # fmt: skip
    first = turn(
        {
            "suggestions": [
                {"reason": "Options.", "changes": [option("A"), option("B"), question]}
            ],
            "review_items": [item],
        }
    )
    _, run = await options_run(service, doc_id, first)
    assert (run.state, run.attempts) == ("succeeded", 1)  # type: ignore[attr-defined]
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    assert waiting.row.changes[-1]["section"] == "open-questions"
    kinds = sorted(t.kind for t in await service.threads(doc_id))
    assert kinds == ["finding", "question"]  # with the no-current-architecture finding


async def test_an_options_run_gets_no_web(service: AuthoringService, meridian_store: MeridianStore):
    doc_id = await tdd(service, meridian_store)
    await service.research.skip_research(doc_id, "Not what this test checks.", operator())
    fake = FakeEngine([THREE], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_options(doc_id)
    await runs.wait_idle()
    assert (fake.verbs, fake.webs) == (["options"], [None])
