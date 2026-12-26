"""An agent writes a new text of the review prompt from the faults of the last reviews
(MERIDIAN-259)."""

import asyncio
import json
import re
from dataclasses import replace
from typing import Any, cast

import pytest
from test_pin_propose import Engine, Session, ok

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    appraise_system,
    part_texts,
    review_around,
    review_system,
)
from meridian.application.improvement.cases import control_cases
from meridian.application.improvement.proposer import (
    PromptProposer,
    Proposal,
    ProposalFailed,
    text_problems,
)
from meridian.application.improvement.replay import ReplayFailed
from meridian.application.improvement.score import Fault

CASES = control_cases()
ORIGINALS = part_texts(REVIEW_PARTS)
FAULTS = {
    "case-one": [Fault("Who pays the fine?", "nothing", "The parent settles it.")],
    "case-two": [Fault("The goal has no metric.", "defect-not-found", "")],
}
FIND, WORTH, WRITE = REVIEW_PARTS


def changed(name: str, extra: str) -> dict[str, str]:
    return {**ORIGINALS, name: f"{ORIGINALS[name]}\n\n{extra}"}


def problems(new: dict[str, str]) -> list[str]:
    return text_problems(new, ORIGINALS, CASES)


def test_the_current_text_passes() -> None:
    assert problems(ORIGINALS) == []


@pytest.mark.parametrize(
    "new", [{FIND: ORIGINALS[FIND], WORTH: ORIGINALS[WORTH]}, {**ORIGINALS, WRITE: " \n"}]
)
def test_a_missing_or_empty_part_is_refused(new: dict[str, str]) -> None:
    [problem] = problems(new)
    assert WRITE in problem and "no text" in problem


def test_only_the_length_of_all_parts_together_counts() -> None:
    whole = sum(map(len, ORIGINALS.values()))
    most = whole * 5 // 4
    longest = {**ORIGINALS, FIND: ORIGINALS[FIND] + "x" * (most - whole)}
    assert problems(longest) == []
    [problem] = problems({**longest, FIND: longest[FIND] + "x"})
    assert str(most) in problem and str(most + 1) in problem


@pytest.mark.parametrize("item", ["REQ-PRI-013", "AC-PRI-008.2", "GOAL-ACME-002"])
def test_an_item_id_of_a_case_is_refused(item: str) -> None:
    [problem] = problems(changed(WORTH, f"Example: {item}."))
    assert item in problem


@pytest.mark.parametrize("item", ["FEAT-ACME-02", "GOAL-LIB-002", "GOAL-ACME-0021"])
def test_an_id_of_a_library_example_passes(item: str) -> None:
    assert problems(changed(WORTH, f"Example: {item}.")) == []


def test_an_id_of_a_case_that_the_original_text_has_passes() -> None:
    originals = changed(WORTH, "Example: GOAL-ACME-002.")
    assert text_problems(originals, originals, CASES) == []


@pytest.mark.parametrize("title", ["Order Tracker", "import\nPRD", "order-tracker"])
def test_the_title_of_a_case_is_refused(title: str) -> None:
    [problem] = problems(changed(FIND, f"Read the {title} with care."))
    assert "title" in problem


def test_a_heading_that_ends_the_section_of_the_part_is_refused() -> None:
    assert problems(changed(FIND, "### Steps\n\nRead.")) == []
    [problem] = problems(changed(FIND, "## Steps\n\nRead."))
    assert "## Steps" in problem


def test_the_fixed_text_around_the_parts_marks_their_places() -> None:
    around = review_around()
    for name, text in ORIGINALS.items():
        assert around.count(f'<part name="{name}"/>') == 1
        assert text not in around
        around = around.replace(f'<part name="{name}"/>', text)
    assert around == review_system()


# -- the session ---------------------------------------------------------------


def proposer(engine: Engine) -> PromptProposer:
    return PromptProposer(cast(Any, engine), ORIGINALS, CASES, "Quote the parent.")


def answered(texts: dict[str, str]) -> EngineTurn:
    return ok({"why": "It asked for facts.", "parts": texts})


GOOD = changed(WORTH, "Read the parent first.")
BAD = changed(WORTH, "Example: REQ-PRI-013.")
NO_ANSWER = EngineTurn(ok=False, structured_output=None, reason="usage limit", usage={})


async def test_the_agent_gets_the_texts_the_faults_and_what_the_judge_counts() -> None:
    engine = Engine([answered(GOOD)])
    current = changed(FIND, "Costs $5.")
    got = await proposer(engine).propose(current, FAULTS)
    assert got == Proposal(GOOD, "It asked for facts.")
    [opened] = engine.opened
    assert (opened["verb"], opened["tools"]) == ("improve", ())
    assert engine.session is not None and engine.session.closed
    [prompt] = engine.session.prompts
    said = [text for faults in FAULTS.values() for f in faults for text in (f.note, f.reason)]
    for text in (*FAULTS, *said, *current, *current.values(), appraise_system()):
        assert text in prompt
    assert "Quote the parent." in prompt
    now, most = sum(map(len, current.values())), sum(map(len, ORIGINALS.values())) * 5 // 4
    assert f"{now} characters" in prompt and f"{most} characters" in prompt


async def test_the_agent_gets_the_reasons_of_the_owner() -> None:
    engine = Engine([answered(GOOD)])
    reasons = ["It invents a value of $5.", "Too long."]
    await PromptProposer(
        cast(Any, engine), ORIGINALS, CASES, "Quote the parent.", refusals=reasons
    ).propose(ORIGINALS, FAULTS)
    assert engine.session is not None
    [prompt] = engine.session.prompts
    _, _, told = prompt.partition("# Why the owner refused earlier texts")
    assert all(reason in told for reason in reasons)


async def test_a_refused_text_gets_one_repair_with_the_problems() -> None:
    engine = Engine([answered(BAD), answered(GOOD)])
    assert (await proposer(engine).propose(ORIGINALS, FAULTS)).texts == GOOD
    assert len(engine.opened) == 1
    assert engine.session is not None and engine.session.closed
    [_, repair] = engine.session.prompts
    assert "REQ-PRI-013" in repair


async def test_an_answer_that_changes_nothing_gets_a_repair() -> None:
    same = {name: f"{text}\n" for name, text in GOOD.items()}
    engine = Engine([answered(same), answered(ORIGINALS)])
    assert (await proposer(engine).propose(GOOD, FAULTS)).texts == ORIGINALS
    assert engine.session is not None
    assert "no part has changed" in engine.session.prompts[1]


async def test_two_bad_answers_raise() -> None:
    engine = Engine([answered(BAD), answered(BAD), answered(GOOD)])
    with pytest.raises(ProposalFailed, match="REQ-PRI-013"):
        await proposer(engine).propose(ORIGINALS, FAULTS)
    assert engine.session is not None and engine.session.closed
    assert len(engine.session.prompts) == 2


@pytest.mark.parametrize("script", [[NO_ANSWER], [answered(BAD), NO_ANSWER]])
async def test_a_turn_with_no_answer_raises_with_its_reason(script: list[EngineTurn]) -> None:
    engine = Engine(script)
    with pytest.raises(ReplayFailed, match="usage limit"):
        await proposer(engine).propose(ORIGINALS, FAULTS)
    assert engine.session is not None and engine.session.closed


async def test_an_error_of_the_engine_is_not_a_lost_try(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fails(_: Session, prompt: str) -> EngineTurn:
        raise OSError("no connection")

    monkeypatch.setattr(Session, "turn", fails)
    engine = Engine([])
    with pytest.raises(ReplayFailed, match="no connection"):
        await proposer(engine).propose(ORIGINALS, FAULTS)
    assert engine.session is not None and engine.session.closed


@pytest.mark.parametrize("name", ["improve-system.md", "improve.md"])
def test_no_prompt_of_the_proposer_has_an_item_id_of_a_control_case(name: str) -> None:
    contents = json.dumps([[d.content for d in c.documents] for c in CASES])
    ids = set(re.findall(r'"id": "([^"]+)"', contents))
    assert "GOAL-ACME-002" in ids
    text = part_texts([name])[name]
    assert [i for i in ids if i in text] == []


async def test_the_new_text_has_the_time_limit_of_its_verb(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(*_: object) -> EngineTurn:
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(Session, "turn", never)
    engine = Engine([])
    limits = {"improve": Limits(time_cap_seconds=0.05)}
    slow = PromptProposer(cast(Any, engine), ORIGINALS, CASES, "Quote the parent.", limits)
    with pytest.raises(ReplayFailed, match="longer than 0.05 s"):
        await slow.propose(ORIGINALS, FAULTS)
    assert engine.session is not None and engine.session.closed


async def test_the_cost_of_both_turns_counts_also_for_a_lost_try() -> None:
    bad, good = (replace(answered(texts), cost_usd=0.25) for texts in (BAD, GOOD))
    assert (await proposer(Engine([bad, good])).propose(ORIGINALS, FAULTS)).cost_usd == 0.5
    with pytest.raises(ProposalFailed) as lost:
        await proposer(Engine([bad, bad])).propose(ORIGINALS, FAULTS)
    assert lost.value.cost_usd == 0.5


async def test_no_control_character_goes_on() -> None:
    texts = {**GOOD, FIND: GOOD[FIND] + "\x00"}
    got = await proposer(Engine([ok({"why": "Short.\x00", "parts": texts})])).propose(
        ORIGINALS, FAULTS
    )
    assert (got.texts, got.why) == (GOOD, "Short.")
