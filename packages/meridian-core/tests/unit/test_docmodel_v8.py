"""Version 8 of the declaration: the `choice` rule."""

import pytest
from pydantic import ValidationError

from meridian.application.docmodel import format_instructions, load_declaration
from meridian.domain.docmodel.model import Section

D = load_declaration()

CHOICE = {"field": "state", "chosen": "chosen", "rejected": "rejected", "reason": "why"}


def _section(choice: dict[str, str], part: str = "structured", holds: str = "list") -> Section:
    fields = [
        {
            "name": "state",
            "type": "tag",
            "values": ["open", "chosen", "rejected"],
            "required": True,
        },
        {"name": "many", "type": "tag", "values": ["a", "b"], "required": True, "many": True},
        {"name": "opt", "type": "tag", "values": ["a", "b"], "required": False},
        {"name": "why", "type": "text", "required": False},
        {"name": "num", "type": "mention", "required": False},
    ]
    raw: dict[str, object] = {
        "id": "s",
        "title": "S",
        "part": part,
        "required": True,
        "guidance": "g",
        "choice": choice,
    }
    if part == "structured":
        raw |= {"holds": holds, "item": {"fields": fields}}
    return Section.model_validate(raw, strict=False)


def test_v8_is_the_default() -> None:
    assert load_declaration(8).version == 8


def test_v8_differs_from_v7_only_by_the_choice_on_solution_options() -> None:
    v7, v8 = load_declaration(7).model_dump(), load_declaration(8).model_dump()
    assert (v7.pop("version"), v8.pop("version")) == (7, 8)
    for dump in (v7, v8):
        for t in dump["document_types"]:
            for s in t["sections"]:
                if t["id"] == "tdd" and s["id"] == "solution-options":
                    assert (s["choice"] is not None) == (dump is v8)
                    s["choice"] = None
    assert v7 == v8


def test_a_valid_choice_parses() -> None:
    assert _section(CHOICE).choice is not None


@pytest.mark.parametrize(
    "bad",
    [
        {**CHOICE, "field": "nope"},
        {**CHOICE, "field": "why"},
        {**CHOICE, "field": "many"},
        {**CHOICE, "field": "opt"},
        {**CHOICE, "rejected": "chosen"},
        {**CHOICE, "chosen": "zzz"},
        {**CHOICE, "reason": "num"},
        {**CHOICE, "reason": "nope"},
    ],
)
def test_a_bad_choice_is_refused(bad: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        _section(bad)


def test_a_choice_on_a_narrative_or_non_list_section_is_refused() -> None:
    with pytest.raises(ValidationError):
        _section(CHOICE, part="narrative")
    with pytest.raises(ValidationError):
        _section(CHOICE, holds="record")


def test_instructions_state_the_choice() -> None:
    text = format_instructions(D, "tdd")
    assert (
        "At most one item is `chosen`. When an item becomes `chosen`, set every other item "
        "to `rejected` and write why in `why_rejected`."
    ) in text
