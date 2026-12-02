"""The tool rules of a verb (MERIDIAN-25, owner design 2026-11-26): the list of allowed
tools, and for each tool a limit of calls, of result size and of time.

Intent: the owner decides which tools an agent type can use and how much. A run that needs
a tool that is not allowed must refuse, and must not run without it in silence. A limit of
one tool must not stop the other tools. With no rule, nothing changes: each tool is allowed
and has no limit."""

import asyncio

import pytest

from meridian.application.assistants.budget import (
    Limits,
    ToolLimits,
    ToolNotAllowed,
    governed,
)
from meridian.application.assistants.engine import EngineTool


def tool(name: str, result: str = "0123456789", delay: float = 0.0) -> EngineTool:
    async def handler(**_: object) -> str:
        await asyncio.sleep(delay)
        return result

    return EngineTool(name, f"The tool {name}.", {"type": "object"}, handler)


async def test_with_no_rule_each_tool_is_given_as_it_is() -> None:
    tools = [tool("read_file"), tool("search")]
    assert governed(tools, Limits(), "review") == tools


async def test_a_tool_that_is_not_allowed_refuses_the_run() -> None:
    limits = Limits(allowed_tools=frozenset({"read_items"}))
    with pytest.raises(ToolNotAllowed, match="review needs the tool read_file"):
        governed([tool("read_items"), tool("read_file")], limits, "review")
    # each tool of the run is allowed: no refusal
    assert len(governed([tool("read_items")], limits, "review")) == 1


async def test_the_calls_of_one_tool_have_a_limit_and_the_other_tools_go_on() -> None:
    limits = Limits(tool_limits={"read_file": ToolLimits(max_calls=2)})
    read, search = governed([tool("read_file"), tool("search")], limits, "review")
    assert [await read.handler(path="a"), await read.handler(path="b")] == ["0123456789"] * 2
    assert await read.handler(path="c") == (
        "the limit of 2 calls of read_file is reached; use what you have"
    )
    assert await search.handler(q="x") == "0123456789"  # another tool: no limit


async def test_a_long_result_is_cut_with_a_note() -> None:
    limits = Limits(tool_limits={"read_file": ToolLimits(result_chars=4)})
    [read] = governed([tool("read_file")], limits, "review")
    assert await read.handler(path="a") == "0123\n(cut at 4 of 10 characters)"
    [short] = governed([tool("read_file", "abc")], limits, "review")
    assert await short.handler(path="a") == "abc"


async def test_a_slow_tool_stops_at_its_time_limit() -> None:
    limits = Limits(tool_limits={"search": ToolLimits(timeout_seconds=0.01)})
    [search] = governed([tool("search", delay=1.0)], limits, "review")
    assert await search.handler(q="x") == "the tool search did not answer in 0.01 seconds"


# Reviewer finding: Claude reports the cached part of the input apart from `input_tokens`,
# so a cap on `input_tokens` alone let a run read 500,000 cached tokens under a cap of
# 200,000. The input cap is on all the input: new, cached and written to the cache.
def test_the_input_cap_counts_the_cached_input_too() -> None:
    from meridian.application.assistants.budget import over_token_cap

    claude = {
        "input_tokens": 10,
        "cache_read_input_tokens": 500,
        "cache_creation_input_tokens": 100,
    }
    assert over_token_cap(claude, Limits(input_tokens=600)) == (
        "610 input tokens used, the cap is 600"
    )
    assert over_token_cap(claude, Limits(input_tokens=610)) is None
    assert over_token_cap({"output_tokens": 5}, Limits(input_tokens=1)) is None
    assert over_token_cap({"output_tokens": 5}, Limits(output_tokens=4)) == (
        "5 output tokens used, the cap is 4"
    )
