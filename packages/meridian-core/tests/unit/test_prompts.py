"""The prompts load from their Markdown files and fill their placeholders verbatim."""

from meridian.application.assistants.prompts import (
    EXTRACT_SYSTEM,
    PRD_DRAFT_SYSTEM,
    REVIEW_SYSTEM,
    REVISE_SYSTEM,
    answer_note,
    details_note,
    extract_prompt,
    prd_draft_prompt,
    review_prompt,
    revise_prompt,
    sources_part,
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
    prompt = revise_prompt("<!-- mdid:b1 -->\nCost $5 {x}", "[]", "[]", "Say $note ${y}", None)
    assert "<!-- mdid:b1 -->\nCost $5 {x}" in prompt
    assert prompt.endswith("Say $note ${y}")
    assert "an empty list `[]` means there are none" in prompt
    assert "`reopened_reason`" in prompt and "`messages`" in prompt
    assert "`reopened_at`" in prompt and "`block_changed`" in prompt


def test_the_review_prompt_fills_its_parts_verbatim_and_explains_the_lists() -> None:
    prompt = review_prompt(
        "<!-- mdid:b1 -->\nCost $5 {x}", "[]", '[{"reason": "save"}]', None, None
    )
    assert "<!-- mdid:b1 -->\nCost $5 {x}" in prompt
    assert '[{"reason": "save"}]' in prompt
    for field in ("`reopened_at`", "`reopened_reason`", "`block_changed`", "`messages`"):
        assert field in prompt


def test_the_review_prompt_carries_the_parent_diff_or_says_there_is_none() -> None:
    diff = "--- PRD revision 1\n+++ PRD revision 2\n-Goal $5 {g}"
    part = review_prompt("doc", "[]", "[]", None, diff).split("# What changed in the parent")[1]
    assert diff in part
    part = review_prompt("doc", "[]", "[]", None, None).split("# What changed in the parent")[1]
    assert "No review request asks about a change in the parent." in part


def test_the_review_system_prompt_states_the_parent_changed_rule() -> None:
    assert "A request of reason `parent_changed` means the parent changed." in REVIEW_SYSTEM
    assert "Do not raise a finding that an open `engine:` finding already states." in REVIEW_SYSTEM


def test_the_review_system_prompt_states_the_rules_of_piece_4() -> None:
    assert "Never raise a rejected item again\nwhile its block is unchanged" in REVIEW_SYSTEM
    assert "Reopen an item at most once." in REVIEW_SYSTEM
    assert "Give one judgement, and only one" in REVIEW_SYSTEM
    assert "A heading, a `<!-- mdid:… -->` marker or an item id is not a quote." in REVIEW_SYSTEM


def test_the_answer_note_names_the_item_and_allows_several_changes() -> None:
    note = answer_note("1b6f")
    assert note.startswith("The owner answered item 1b6f in its replies")
    assert "with\nevery change it needs" in note
    assert "If the replies ask a question\nand give no answer, suggest nothing." in note


def test_the_review_agent_does_not_ask_the_owner_to_edit() -> None:
    assert "you do not ask the owner\nto edit it" in REVIEW_SYSTEM


def test_the_revise_and_review_prompts_carry_the_parent_before_the_items() -> None:
    parent = "<!-- mdid:p1 -->\nGoal $5 {g}"
    for prompt in (
        revise_prompt("doc", "[]", "[]", "note", parent),
        review_prompt("doc", "[]", "[]", parent, None),
    ):
        part = prompt.split("# The parent document\n")[1].split("# The items on the document")[0]
        assert parent in part
    for prompt in (
        revise_prompt("doc", "[]", "[]", "note", None),
        review_prompt("doc", "[]", "[]", None, None),
    ):
        part = prompt.split("# The parent document\n")[1].split("# The items on the document")[0]
        assert "This document has no parent." in part


def test_the_extract_system_prompt_states_the_feature_rules() -> None:
    text = " ".join(EXTRACT_SYSTEM.split())  # the file wraps its lines
    assert "You propose features. The owner decides." in text
    assert "its own acceptance criteria (FR-1.14a)" in text
    assert "each feature delivers value independently, or different roles own the work" in text
    assert (
        "the requirements break without each other, complete one task together, or fit"
        " naturally into one sentence"
    ) in text
    assert "Claim every goal of the PRD with at least one feature." in text
    assert "give `block_id: null` and `after: null` in each insert" in text


def test_the_extract_prompt_fills_the_prd_verbatim() -> None:
    prompt = extract_prompt("<!-- mdid:b1 -->\nCost $5 {x} $prd")
    assert "<!-- mdid:b1 -->\nCost $5 {x} $prd" in prompt


def test_the_details_note_names_the_feature_verbatim() -> None:
    note = details_note("FEAT-$X-{01}")
    assert note.startswith("Draft the requirements, acceptance criteria and NFRs of FEAT-$X-{01}.")
    assert "Suggest nothing for other features." in note


def test_the_sources_part_names_the_skipped_sources_with_or_without_tools() -> None:
    with_tools = sources_part("- app@abc", "empty", review=False)
    assert "- app@abc" in with_tools and "no commit, so you cannot read them: empty." in with_tools
    without = sources_part("", "empty", review=True)
    assert "cannot read the code" in without
    assert "no commit, so you cannot read them: empty." in without
    assert "Check the entries" not in without
    assert "\n\n\n" not in sources_part("", "", review=False)
