"""The prompts load from their Markdown files and fill their placeholders verbatim."""

from meridian.application.assistants.prompts import (
    PRD_DRAFT_SYSTEM,
    REVISE_SYSTEM,
    prd_draft_prompt,
    revise_prompt,
)


def test_the_system_prompt_says_who_decides() -> None:
    assert "You draft. The owner decides." in PRD_DRAFT_SYSTEM


def test_the_revise_prompt_says_how_to_name_blocks_and_items() -> None:
    assert "a split or merge is one suggestion" in REVISE_SYSTEM
    assert "Refer to existing blocks by their block id; give new items a label." in REVISE_SYSTEM
    assert "the payload (`markdown` or `item`) is null" in REVISE_SYSTEM
    assert "goes to the end of its section" in REVISE_SYSTEM


def test_brief_text_with_dollars_and_braces_reaches_the_prompt_verbatim() -> None:
    prompt = prd_draft_prompt("Plan $5 {tier}", "Costs $title a month", "Use ${x} pricing")
    assert "Plan $5 {tier}" in prompt
    assert "Costs $title a month" in prompt
    assert "Use ${x} pricing" in prompt


def test_the_revise_prompt_fills_its_parts_verbatim_and_explains_the_lists() -> None:
    prompt = revise_prompt("<!-- mdid:b1 -->\nCost $5 {x}", "[]", "[]", "Say $note ${y}")
    assert "<!-- mdid:b1 -->\nCost $5 {x}" in prompt
    assert prompt.endswith("Say $note ${y}")
    assert "an empty list `[]` means there are none" in prompt
    assert "`reopened_reason`" in prompt and "`messages`" in prompt
