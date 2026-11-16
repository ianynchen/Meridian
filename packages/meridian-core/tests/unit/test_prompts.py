"""The prompts load from their Markdown files and fill their placeholders verbatim."""

from meridian.application.assistants.prompts import PRD_DRAFT_SYSTEM, prd_draft_prompt


def test_the_system_prompt_says_who_decides() -> None:
    assert "You draft. The owner decides." in PRD_DRAFT_SYSTEM


def test_brief_text_with_dollars_and_braces_reaches_the_prompt_verbatim() -> None:
    prompt = prd_draft_prompt("Plan $5 {tier}", "Costs $title a month", "Use ${x} pricing")
    assert "Plan $5 {tier}" in prompt
    assert "Costs $title a month" in prompt
    assert "Use ${x} pricing" in prompt
