"""The examples in a review of an FRD (MERIDIAN-295, parts 1, 4 and 6): which requirements the
session examines, how its examples are stored, and when an old one is withdrawn."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import json
from typing import Any
from uuid import UUID

import pytest
from metric_recorder import MetricRecorder
from test_design_runner import detailing
from test_draft_runner import FakeEngine
from test_example_answers import (  # noqa: F401 (fixtures)
    FEE,
    LEND,
    STATEMENTS,
    Case,
    case,
    criterion,
    ratify,
    service,
)
from test_explain_pass import explained, part
from test_frd import latest, reviewed
from test_rating_pass import rated
from test_review_coherence import answers
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import (
    AuthoringService,
    BlockEdit,
    ChecksFailed,
    RatificationRefused,
)
from meridian.application.authoring.examples import EXAMPLE_CLASS, Example, note_of
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import ThreadRow
from meridian.domain.docmodel import DocFinding

WITHDRAWN = ("withdrawn", "The text changed after this example")
FINDING = {
    "kind": "finding", "rating": "advisory", "section": "functional-requirements", "item": LEND,
    "note": "It does not say for how long.", "class": "missing",
    "quote": "The system lends a book to one reader.",
}  # fmt: skip


def shown(requirement: str = FEE, quote: str | None = None, **parts: str) -> dict[str, str]:
    """An example as the session gives it."""
    return {
        "requirement": requirement,
        "quote": quote or STATEMENTS[requirement],
        "given": "a book that is due on Monday",
        "when": "the reader returns it on Tuesday at 00:01",
        "then": "the fee is one full day",
        "why": "One minute costs the same as a full day.",
        "proposal": "Add a grace period of one hour.",
        **parts,
    }


def found(*examples: dict[str, str]) -> EngineTurn:
    return turn({"examples": list(examples)})


NO_OUTPUT = (turn(None), turn(None))  # both turns of a session: it failed


async def reviewing(
    service: AuthoringService,
    doc_id: UUID,
    *script: Any,
    first: EngineTurn | None = None,
    on: bool = True,
    rating: bool = False,
    explain: bool = False,
    limits: dict[str, Limits] | None = None,
) -> tuple[Any, FakeEngine]:
    """(the run, its engine): the owner's Review of the document. The review session gives `first`
    (None: no item); the sessions after it play `script`."""
    await service.request_review(doc_id, operator())
    fake = FakeEngine([first or turn(review()), *script])
    settings = RunnerSettings(
        examples_pass=on, rating_pass=rating, explain_pass=explain, limits=limits or {}
    )
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake, settings=settings))
    run = await chains.start_review(doc_id)
    await chains.wait_idle()
    run = await service.get_run(run.id)
    assert run.state == "succeeded", (run.reason, run.usage)
    return run, fake


def examined(fake: FakeEngine) -> list[str] | None:
    """The requirements that the prompt of the examples session lists; None: no such session."""
    if "examples" not in fake.verbs:
        return None
    prompt = fake.sessions[fake.verbs.index("examples")][3].prompts[0]
    listed = prompt.split("# The requirements to examine")[1].split("\n# ")[0]
    return list(json.loads(listed[listed.index("[") : listed.rindex("]") + 1]))


async def examples(case: Case) -> list[ThreadRow]:
    return [t for t in await case.service.threads(case.frd) if t.class_ == EXAMPLE_CLASS]


async def states(case: Case) -> list[tuple[str, str | None]]:
    return [(t.state, t.state_reason) for t in await examples(case)]


async def say(case: Case, requirement: str, statement: str) -> None:
    """The owner changes the statement of `requirement` by hand."""
    await edit(case, "functional-requirements", requirement, statement=statement)


async def edit(case: Case, section: str, item_id: str, **fields: object) -> None:
    now = await case.item(section, item_id)
    kept = {k: v for k, v in now.items() if k not in ("id", "block_id", "authored_by")}
    await case.service.save(
        case.frd, base_seq=await case.seq(), proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(now["block_id"]), fields=kept | fields)],
    )  # fmt: skip


async def fix_another_finding(case: Case) -> None:
    """The owner accepts a fix that adds a criterion to the requirement of the fee."""
    fix = await case.suggest([criterion(FEE, "one hour is free")], None)
    await case.service.accept_suggestion(fix, operator())


async def change_the_prd(case: Case) -> None:
    """The PRD gets another persona text and is ratified again."""
    prd_id = (await case.service.document(case.frd)).parent_id
    assert prd_id is not None
    row = await case.store.latest_revision(prd_id)
    assert row is not None
    [persona] = (await latest(case.store, prd_id)).structured["personas"]
    kept = {k: v for k, v in persona.items() if k not in ("id", "block_id", "authored_by")}
    changed = BlockEdit(
        block_id=str(persona["block_id"]), fields=kept | {"description": "Packs and sends."}
    )
    saved = await case.service.save(
        prd_id, base_seq=row.seq, proposal_id=None, actor=operator(), edits=[changed]
    )
    await reviewed(case.service, prd_id)
    await case.service.ratify(prd_id, revision_seq=saved.seq, actor=operator())


async def test_the_first_review_stores_the_examples_and_ratify_waits(
    case: Case, measured: MetricRecorder
) -> None:
    run, fake = await reviewing(case.service, case.frd, found(shown()))

    assert fake.verbs == ["review", "examples"]
    assert examined(fake) == [FEE, LEND]
    [thread] = await examples(case)
    block = (await case.item("functional-requirements", FEE))["block_id"]
    assert (thread.kind, thread.severity, thread.state) == ("question", "blocking", "open")
    assert thread.block_id == block and thread.session_id == fake.sessions[1][0]
    example = Example.of(thread)
    assert example is not None
    assert {k: v for k, v in example.as_json().items() if k != "read"} == shown()
    assert await case.service.example_current(thread)
    messages = await case.service.thread_messages(case.frd)
    assert [m.body for m in messages if m.thread_id == thread.id] == [note_of(example)]
    assert run.usage["new_blocking"] == 0
    assert (run.usage["examples"]["state"], run.usage["examples"]["examples"]) == ("ok", 1)
    points = measured.metrics()[0]["meridian.examples"].data.data_points
    assert [(dict(p.attributes or {}), p.value) for p in points] == [  # type: ignore[union-attr]
        ({"meridian.result": "raised"}, 1)
    ]
    with pytest.raises(RatificationRefused, match="1 blocking item open"):
        await ratify(case)


async def test_after_five_correct_the_review_is_a_re_check_with_no_new_example(case: Case) -> None:
    for n in (3, 4, 5):
        await add(case.service, case.store, case.frd, "functional-requirements",
                  {"label": "R1", "statement": f"It does {n}.", "feature": "FEAT-ACME-01"})  # fmt: skip
        await add(case.service, case.store, case.frd, "acceptance-criteria",
                  {"requirement": f"REQ-ACME-00{n}",
                   "criterion": {"shape": "invariant", "always": f"It is {n}."}})  # fmt: skip
    five = [shown(), shown(LEND), *(shown(f"REQ-ACME-00{n}", f"It does {n}.") for n in (3, 4, 5))]
    await reviewing(case.service, case.frd, found(*five))
    for thread in await examples(case):
        await case.service.accept_item(thread.id, operator())

    run, fake = await reviewing(case.service, case.frd)

    assert run.usage["review_scope"] == "narrow"
    assert fake.verbs == ["review"] and "examples" not in run.usage
    assert [s for s, _ in await states(case)] == ["accepted"] * 5
    await ratify(case)


async def test_only_a_changed_statement_is_examined_again(case: Case) -> None:
    await reviewing(case.service, case.frd, found())
    await say(case, LEND, "The system lends a book to two readers.")
    run, fake = await reviewing(
        case.service, case.frd, found(shown(LEND, "lends a book to two readers"))
    )

    assert examined(fake) == [LEND]
    # an example is no result of the re-check itself
    assert run.usage["result"] == (
        "Narrow re-check: 0 blocking; 0 advisory listed (not required for Ratify)"
    )
    assert run.usage["new_blocking"] == 0

    [thread] = await examples(case)
    await case.service.accept_item(thread.id, operator())
    await edit(
        case, "acceptance-criteria", "AC-ACME-001.1",
        criterion={"shape": "invariant", "always": "There is a fee."},
    )  # fmt: skip
    run, fake = await reviewing(case.service, case.frd)
    assert examined(fake) is None and "examples" not in run.usage


async def test_an_answered_requirement_is_left_out_when_its_statement_changes(case: Case) -> None:
    await reviewing(case.service, case.frd, found(shown()))
    [thread] = await examples(case)
    await case.service.reject_item(thread.id, "Nobody does this.", operator())
    await say(case, FEE, "The system charges one fee.")
    _, fake = await reviewing(case.service, case.frd)

    assert examined(fake) is None


async def test_a_ratified_frd_gets_no_examples_on_unchanged_requirements(case: Case) -> None:
    await ratify(case)
    await change_the_prd(case)
    run, fake = await reviewing(case.service, case.frd)
    assert examined(fake) is None and "examples" not in run.usage

    await say(case, LEND, "The system lends a book to two readers.")
    _, fake = await reviewing(case.service, case.frd, found())
    assert examined(fake) == [LEND]


async def test_a_ratification_after_the_last_good_session_is_the_base(case: Case) -> None:
    """The owner ratifies a change whose session failed: it is not examined after that."""
    await reviewing(case.service, case.frd, found())
    await say(case, FEE, "The system charges one fee.")
    await reviewing(case.service, case.frd, *NO_OUTPUT)
    await ratify(case)
    await change_the_prd(case)
    run, fake = await reviewing(case.service, case.frd)
    assert examined(fake) is None and "examples" not in run.usage

    await say(case, LEND, "The system lends a book to two readers.")
    _, fake = await reviewing(case.service, case.frd, found())
    assert examined(fake) == [LEND]

    # and a good session after the ratification is the base again
    _, fake = await reviewing(case.service, case.frd)
    assert examined(fake) is None


async def test_a_stale_example_is_withdrawn_and_its_requirement_examined_again(
    case: Case, measured: MetricRecorder
) -> None:
    await reviewing(case.service, case.frd, found(shown(), shown(LEND)))
    await fix_another_finding(case)
    _, fake = await reviewing(case.service, case.frd, found(shown(given="a book due on Friday")))

    assert examined(fake) == [FEE]
    assert await states(case) == [WITHDRAWN, ("open", None), ("open", None)]
    [old, _, new] = await examples(case)
    base = await case.store.latest_revision(case.frd)
    assert base is not None and old.decided_on_revision == base.id
    assert await case.service.example_current(new)
    points = measured.metrics()[0]["meridian.examples"].data.data_points
    assert {(p.attributes or {})["meridian.result"]: p.value for p in points} == {  # type: ignore[union-attr]
        "raised": 3, "withdrawn": 1,
    }  # fmt: skip


async def test_a_withdrawn_example_does_not_come_back_after_a_good_session(case: Case) -> None:
    await reviewing(case.service, case.frd, found(shown()))
    await fix_another_finding(case)
    await reviewing(case.service, case.frd, found())
    _, fake = await reviewing(case.service, case.frd)

    assert await states(case) == [WITHDRAWN] and examined(fake) is None


async def test_after_a_failed_session_the_next_review_examines_the_same(case: Case) -> None:
    """The stale example stays open, so approval still waits."""
    await reviewing(case.service, case.frd, found(shown()))
    await fix_another_finding(case)
    run, fake = await reviewing(case.service, case.frd, *NO_OUTPUT)

    assert examined(fake) == [FEE] and run.usage["examples"]["state"] == "failed"
    assert await states(case) == [("open", None)]
    _, fake = await reviewing(case.service, case.frd, found())
    assert examined(fake) == [FEE]
    assert await states(case) == [WITHDRAWN]


async def test_an_example_withdrawn_by_hand_is_examined_until_a_session_succeeds(
    case: Case,
) -> None:
    """The owner edits the statement and then takes the edit back: no block has a change, but
    the example is gone."""
    await reviewing(case.service, case.frd, found(shown()))
    await say(case, FEE, "The system charges one fee.")
    await say(case, FEE, STATEMENTS[FEE])
    assert [s for s, _ in await states(case)] == ["withdrawn"]

    for script, expected in ((NO_OUTPUT, [FEE]), ((found(),), [FEE]), ((), None)):
        _, fake = await reviewing(case.service, case.frd, *script)
        assert examined(fake) == expected


async def test_with_the_switch_off_a_stale_example_is_only_withdrawn(case: Case) -> None:
    await reviewing(case.service, case.frd, found(shown(), shown(LEND)))
    await fix_another_finding(case)
    run, fake = await reviewing(case.service, case.frd, on=False)

    assert fake.verbs == ["review"] and "examples" not in run.usage
    assert await states(case) == [WITHDRAWN, ("open", None)]
    _, fake = await reviewing(case.service, case.frd, found())  # on again
    assert examined(fake) == [FEE]


async def test_a_failed_session_leaves_the_review_its_own_items(case: Case) -> None:
    run, _ = await reviewing(
        case.service, case.frd, *NO_OUTPUT, first=turn(review(new_items=[FINDING]))
    )

    assert run.usage["examples"]["state"] == "failed" and run.usage["examples"]["reason"]
    notes = [m.body for m in await case.service.thread_messages(case.frd)]
    assert FINDING["note"] in notes and await examples(case) == []


async def test_a_failed_read_for_the_examples_does_not_fail_the_review(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(*_: Any) -> None:
        raise ConnectionError("no database")

    monkeypatch.setattr(case.service, "latest_ratification", fails)
    run, fake = await reviewing(case.service, case.frd)

    assert fake.verbs == ["review"] and run.usage["examples"]["state"] == "failed"
    assert run.usage["examples"]["reason"] == "ConnectionError: no database"


async def test_the_rater_and_the_explain_session_do_not_see_an_example(case: Case) -> None:
    _, fake = await reviewing(
        case.service, case.frd, found(shown()), rated((1, "advisory")), explained(part(1)),
        first=turn(review(new_items=[FINDING])), rating=True, explain=True,
    )  # fmt: skip

    assert fake.verbs == ["review", "examples", "rate", "explain"]
    for _, _, _, session in fake.sessions[2:]:
        [prompt] = session.prompts
        assert FINDING["note"] in prompt and shown()["given"] not in prompt
    assert [t.explanation is None for t in await examples(case)] == [True]


async def test_the_session_reads_the_new_findings_and_the_earlier_answers(case: Case) -> None:
    await reviewing(case.service, case.frd, found(shown()))
    [thread] = await examples(case)
    await case.service.reject_item(thread.id, "Nobody does this.", operator())
    await say(case, LEND, "The system lends a book to two readers.")
    finding = {**FINDING, "quote": "lends a book to two readers"}
    _, fake = await reviewing(
        case.service, case.frd, found(), first=turn(review(new_items=[finding]))
    )

    prompt = fake.sessions[1][3].prompts[0]
    assert str(finding["note"]) in prompt and "Nobody does this." in prompt


async def test_the_session_stays_in_the_time_of_the_review(case: Case) -> None:
    run, fake = await reviewing(
        case.service, case.frd, limits={"review": Limits(time_cap_seconds=100)}
    )

    assert fake.verbs == ["review"] and run.usage["examples"]["state"] == "failed"
    assert "seconds left of the run's time cap" in run.usage["examples"]["reason"]


async def test_a_repeated_attempt_uses_the_examples_of_the_first(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply, calls = case.service.apply_review, 0

    async def refuse_once(*args: Any, **kwargs: Any) -> list[UUID]:
        nonlocal calls
        calls += 1
        if calls == 1:
            text = "the reply is blank"
            raise ChecksFailed(
                [DocFinding(code="door-blank", section=None, item=None, field=None, message=text)]
            )
        return await apply(*args, **kwargs)

    monkeypatch.setattr(case.service, "apply_review", refuse_once)
    run, fake = await reviewing(case.service, case.frd, found(shown()), turn(review()))

    assert run.attempts == 2 and fake.verbs == ["review", "examples"]
    assert run.usage["examples"]["examples"] == 1 and len(await examples(case)) == 1


async def test_a_prd_and_a_tdd_have_no_examples(
    case: Case, service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id = (await service.document(case.frd)).parent_id
    assert prd_id is not None
    tdd_id = await detailing(service, meridian_store)
    for doc_id, output in ((prd_id, review()), (tdd_id, review(coherence=answers()))):
        run, fake = await reviewing(service, doc_id, first=turn(output))
        assert fake.verbs == ["review"] and "examples" not in run.usage
