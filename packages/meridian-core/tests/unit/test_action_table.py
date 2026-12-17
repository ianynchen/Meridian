"""The table of the agent's actions (MERIDIAN-200): the names, words and limits in one place."""

from meridian.application.assistants.actions.table import (
    _ENTRIES,
    ACTIONS,
    agent_types,
    limits_for,
    next_follows,
    run_names,
    session_names,
    words,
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


def test_a_name_with_no_entry_is_its_own_words():
    assert words("old-action") == ("working (old action)", "old action")
    assert next_follows("old-action") is False


def test_no_two_entries_have_one_name():
    assert len(ACTIONS) == len(_ENTRIES)


def test_the_agent_type_of_each_name():
    by_type: dict[str, set[str]] = {}
    for name, kind in agent_types().items():
        by_type.setdefault(kind, set()).add(name)
    assert by_type == {
        "drafter": {"draft", "extract", "detail"},
        "designer": {"options", "design", "design-details", "low-level-design", "plan"},
        "editor": {"revise", "plan-fix"},
        "reviewer": {"review", "builder", "executor", "consistency", "system-review", "rate",
                     "complete"},
        "recorder": {"decisions", "explain", "owner_brief"},
        "researcher": {"describe", "research", "research-skip", "check-propose", "lookup"},
        "coder": {"code"},
    }  # fmt: skip


def test_the_shipped_limits() -> None:
    for name in ("describe", "design", "low-level-design", "code-review"):
        assert limits_for({}, name) == Limits(tool_calls=150)
    assert limits_for({}, "code") == Limits(time_cap_seconds=3600.0, tool_calls=400)
    assert limits_for({}, "revise") == limits_for({}, None) == Limits()


def test_a_shipped_limit_does_not_hide_the_size_of_the_runner() -> None:
    assert size_for({}, "design", "prompt_chars", 1000) == 1000
