"""The decisions run against the real scratch stores (Meridian and Binnacle), with the scripted
fake engine (TDD slice 4, Task 2): start rules, the repair loop over the three checks, the
recorded drafts, the ratified markdown in the prompt and the sources."""

import json
from pathlib import Path
from uuid import UUID

import jsonschema
import pytest
from binnacle_core import Binnacle
from test_describe_runner import repo
from test_draft_runner import FakeEngine, prompts_used
from test_revise_runner import turn
from test_tdd_ratify import add, chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import ste_system
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService, RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.sweep import DecisionSweep, Draft, sweep_items

CHOSEN, REJECTED, SETTLED = "OPT-ACME-01", "OPT-ACME-02", "DD-ACME-01"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
async def sweep(store: Binnacle) -> DecisionSweep:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DecisionSweep(store)


def draft(item: str) -> dict[str, object]:
    return {
        "item": item,
        "scenario": f"Scenario of {item}.",
        "decision": f"Decision {item}.",
        "rationale": "Because.",
        "alternatives": [{"option": "Other", "why_rejected": "Slower."}],
        "consequences": "Some.",
    }


def records(*items: str) -> EngineTurn:
    return turn({"records": [draft(i) for i in items]})


def runner(
    service: AuthoringService,
    sweep: DecisionSweep | None,
    *script: EngineTurn,
    sources: dict[str, Path] | None = None,
) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    return fake, DraftRunner(service, load_declaration(), fake, sources, sweep=sweep)


async def ratified_tdd(service: AuthoringService, store: MeridianStore) -> UUID:
    _, _, tdd_id = await chain(service, store)
    await complete_tdd(service, store, tdd_id)
    await ratify(service, store, tdd_id)
    return tdd_id


async def test_a_run_records_both_drafts_and_succeeds(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, store: Binnacle
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    assert await runs.can_record_decisions(tdd_id)
    run = await runs.start_decisions(tdd_id)
    assert run is not None and run.verb == "decisions"
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    used = await prompts_used(service, run.id)
    assert {"ste.md", "decisions-system.md", "decisions.md"} <= used
    assert sorted((d.item, d.status) for d in await sweep.listing(tdd_id)) == [
        (SETTLED, "waiting"),
        (CHOSEN, "waiting"),
    ]
    # MERIDIAN-86: the record's scenario and alternatives come from the renamed fields.
    assert {d.scenario for d in await sweep.listing(tdd_id)} == {
        f"Scenario of {CHOSEN}.",
        f"Scenario of {SETTLED}.",
    }
    assert not await runs.can_record_decisions(tdd_id)
    # The same ratification has nothing left.
    assert await runs.start_decisions(tdd_id) is None
    (_, system, schema, _) = fake.sessions[0]
    assert "decision record" in system
    assert system.startswith(ste_system())  # every verb's system prompt starts with it
    assert schema["required"] == ["records"]
    # MERIDIAN-86: a schema list named `options_considered` makes the API refuse the turn
    # (`reasoning_extraction`); the record fields are `scenario` and `alternatives`.
    assert "options_considered" not in json.dumps(schema)
    record = schema["properties"]["records"]["items"]  # type: ignore[index]
    assert set(record["required"]) == {
        "item",
        "scenario",
        "decision",
        "rationale",
        "alternatives",
        "consequences",
    }


async def test_the_repair_turn_names_a_missing_record(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(CHOSEN), records(CHOSEN, SETTLED))
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    prompts = fake.sessions[0][3].prompts
    assert "decisions-missing" in prompts[1] and f"{SETTLED} has no record" in prompts[1]


@pytest.mark.parametrize(
    ("first", "message"),
    [
        ((CHOSEN, SETTLED, "DD-ACME-02"), "DD-ACME-02 is not a decision to record"),
        ((CHOSEN, CHOSEN, SETTLED), f"{CHOSEN} has more than one record"),
    ],
)
async def test_the_repair_turn_names_an_unknown_and_a_repeated_item(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    first: tuple[str, ...],
    message: str,
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(*first), records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert message in fake.sessions[0][3].prompts[1]
    assert len(await sweep.listing(tdd_id)) == 2


async def test_three_bad_turns_fail_the_run_and_record_nothing(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, *[records(CHOSEN)] * 3)
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert done.state == "failed" and f"{SETTLED} has no record" in (done.reason or "")
    assert await sweep.listing(tdd_id) == []


async def test_an_unratified_tdd_raises_and_an_frd_gives_none(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    _, frd_id, tdd_id = await chain(service, meridian_store)
    _, runs = runner(service, sweep)
    with pytest.raises(ValueError, match="^The document is not ratified$"):
        await runs.start_decisions(tdd_id)
    assert await runs.start_decisions(frd_id) is None
    assert not await runs.can_record_decisions(tdd_id)
    assert not await runs.can_record_decisions(frd_id)
    _, no_sweep = runner(service, None)
    assert not await no_sweep.can_record_decisions(tdd_id)
    assert await service.runs_for(tdd_id) == []


async def test_the_first_prompt_holds_the_ratified_markdown_and_the_items(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    await add(
        service, meridian_store, tdd_id, "risks", {"risk": "Edited later.", "mitigation": "x"}
    )
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    assert "Edited later." not in prompt
    assert "Which queue?" in prompt
    items, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("[\n") :])
    assert [i["item"] for i in items] == [CHOSEN, SETTLED]
    assert items[0]["alternatives"] == [{"item": REJECTED, "why_rejected": "Slower."}]
    assert items[1]["alternatives"] == []


async def test_a_second_run_sends_only_the_items_not_yet_recorded(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    # As if an earlier run recorded one item and then failed.
    doc = (await service.document_view(tdd_id)).document
    ratification = await service.latest_ratification(tdd_id)
    assert ratification is not None
    stored = await service.stored_revision(ratification.revision_id)
    items = sweep_items(load_declaration().document_type(doc.doc_type), stored.structured)
    first = next(i for i in items if i.item_id == CHOSEN)
    await sweep.record(
        document_id=tdd_id,
        title=doc.title,
        run_id=UUID(int=1),
        items=items,
        drafts=[Draft(first.item_id, "c", "d", "r", (), "q")],
    )
    fake, runs = runner(service, sweep, records(SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    section = prompt[prompt.index("# The items to record") :]
    sent, _ = json.JSONDecoder().raw_decode(section[section.index("[\n") :])
    assert [i["item"] for i in sent] == [SETTLED]
    assert (await service.runs_for(tdd_id))[-1].state == "succeeded"
    assert sorted((d.item, d.status) for d in await sweep.listing(tdd_id)) == [
        (SETTLED, "waiting"),
        (CHOSEN, "waiting"),
    ]


async def test_the_run_gets_the_read_tools_when_sources_are_configured(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, tmp_path: Path
):
    tdd_id = await ratified_tdd(service, meridian_store)
    repo(tmp_path / "app", {"a.py": "x = 1\n"})
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED), sources={"app": tmp_path / "app"})
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    session = fake.sessions[0][3]
    assert {t.name for t in session.tools} == {"list_files", "read_file", "search", "read_items"}


UNFINISHED = "Ratify is not finished: the decisions are not recorded"
COMPONENT = "COMP-ACME-01"


async def test_a_failed_decisions_run_leaves_ratify_unfinished(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, *[records(CHOSEN)] * 3)
    assert await service.decisions_pending(tdd_id)  # ratified, nothing recorded yet
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert await service.decisions_pending(tdd_id)
    assert await runs.can_record_decisions(tdd_id)  # the owner retries


async def test_child_start_is_refused_while_decisions_are_pending(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    runner(service, sweep)
    with pytest.raises(ValueError, match=UNFINISHED):
        await service.start_child(tdd_id, operator(), COMPONENT)


async def test_child_ratify_is_refused_while_parent_decisions_are_pending(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    child = await service.start_child(tdd_id, operator(), COMPONENT)  # before the runner wires
    runner(service, sweep)
    gate = await service.gate(child.id)
    assert not gate.can_ratify and gate.reasons[0] == UNFINISHED
    with pytest.raises(RatificationRefused, match=UNFINISHED):
        await service.ratify(child.id, revision_seq=1, actor=operator())


async def test_record_the_decisions_success_clears_it(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert not await service.decisions_pending(tdd_id)
    await service.start_child(tdd_id, operator(), COMPONENT)


async def test_a_second_ratify_with_the_same_content_stays_finished(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    recorded = await sweep.listing(tdd_id)
    await ratify(service, meridian_store, tdd_id)
    assert not await service.decisions_pending(tdd_id)
    assert await sweep.listing(tdd_id) == recorded
    assert UNFINISHED not in (await service.gate(tdd_id)).reasons


async def test_decisions_output_uses_rationale_and_is_stored_as_the_record_reasoning(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, store: Binnacle
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    shown = await sweep.listing(tdd_id)
    got = await store.get_many([d.decision_id for d in shown])
    assert got and all("Because." in repr(d) for d in got)
    # MERIDIAN-86: the output's `alternatives` are stored as the record's options considered.
    assert all(
        [(o.option, o.why_rejected) for o in d.options_considered] == [("Other", "Slower.")]
        for d in got
    )


async def test_decisions_output_with_reasoning_is_refused_by_the_schema(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    schema = fake.sessions[0][2]
    old = {**draft(CHOSEN), "reasoning": "Because."}
    del old["rationale"]
    validator = jsonschema.Draft202012Validator(schema)
    assert validator.is_valid({"records": [draft(CHOSEN)]})
    assert not validator.is_valid({"records": [old]})


async def test_a_turn_that_loses_its_session_gets_a_new_session(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    """MERIDIAN-86: after an API refusal the session cannot continue ("Start a new session
    to continue"), so the next attempt opens a new session and sends the full input."""
    tdd_id = await ratified_tdd(service, meridian_store)
    lost = EngineTurn(
        ok=False, structured_output=None, reason="API Error: refused", usage={}, session_lost=True
    )
    fake, runs = runner(service, sweep, lost, records(CHOSEN, SETTLED))
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert len(fake.sessions) == 2
    (first_id, system, schema, first), (second_id, system2, schema2, second) = fake.sessions
    assert first_id != second_id and (system2, schema2) == (system, schema)
    assert first.closed  # the lost session is closed, not left open
    assert first.prompts[0] in second.prompts[0]  # the full input again
