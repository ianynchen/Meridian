"""The table of the agent's actions (MERIDIAN-200): the names, words and limits in one place."""

from meridian.application.assistants.actions.table import (
    ACTIONS,
    limits_for,
    run_names,
    session_names,
)
from meridian.application.assistants.budget import Limits, size_for


def test_the_names_are_the_ones_of_the_cli_before() -> None:
    assert run_names() == {
        "draft", "revise", "review", "extract", "detail", "describe", "options", "design",
        "design-details", "low-level-design", "decisions", "lookup", "builder", "consistency",
        "plan", "plan-fix", "research", "research-skip", "system-review", "code",
    }  # fmt: skip
    assert session_names() == {
        "rate", "explain", "complete", "owner_brief", "executor", "check-propose",
    }  # fmt: skip


def test_each_run_has_its_words() -> None:
    assert [a.name for a in ACTIONS.values() if a.kind == "run" and not (a.doing and a.noun)] == []


def test_each_key_is_the_name_of_its_entry() -> None:
    assert all(key == action.name for key, action in ACTIONS.items())


def test_the_shipped_limits() -> None:
    for name in ("describe", "design", "low-level-design", "code-review"):
        assert limits_for({}, name) == Limits(tool_calls=150)
    assert limits_for({}, "code") == Limits(time_cap_seconds=3600.0, tool_calls=400)
    assert limits_for({}, "revise") == limits_for({}, None) == Limits()


def test_a_shipped_limit_does_not_hide_the_size_of_the_runner() -> None:
    assert size_for({}, "design", "prompt_chars", 1000) == 1000
