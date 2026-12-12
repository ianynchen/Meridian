"""The prompt size rule: reduce parts, in order, until the prompt fits."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from meridian.application.assistants.engine import EngineTool

DEFAULT_PROMPT_CHARS = 300_000
DEFAULT_READ_CHARS = 300_000
DEFAULT_TOOL_CALLS = 60


@dataclass(frozen=True)
class ToolLimits:
    """The limits of one tool in one session (MERIDIAN-25); `None` is no limit: the number
    of calls, the size of one result in characters, and the time of one call."""

    max_calls: int | None = None
    result_chars: int | None = None
    timeout_seconds: float | None = None


class ToolNotAllowed(ValueError):
    """A run needs a tool that the configuration does not allow for its verb."""


@dataclass(frozen=True)
class Limits:
    """The limits of one verb's runs; `None` is no limit. `time_cap_seconds` is the cap of
    every run, also one with no tools (owner ruling: 1800 s for all verbs); `max_attempts` counts
    the first turn (FR-1.15); `tool_calls` is the broker's cap per session."""

    time_cap_seconds: float | None = 1800.0
    tool_calls: int | None = DEFAULT_TOOL_CALLS
    max_attempts: int | None = 3
    #: The size of a prompt (over it, parts are reduced) and of all tool results of one run.
    prompt_chars: int | None = DEFAULT_PROMPT_CHARS
    read_chars: int | None = DEFAULT_READ_CHARS
    #: The soft token caps of one run (MERIDIAN-25): checked after each turn; a turn that
    #: passes a cap is kept, and no more turn is sent after it. `None`: no cap.
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: The tools that a session of the verb can have; `None`: each tool.
    allowed_tools: frozenset[str] | None = None
    #: The limits of a tool, by its name; a tool that is not named has none.
    tool_limits: Mapping[str, ToolLimits] = field(default_factory=dict)


#: The shipped limits of the verbs that read much or write code; every other verb has `Limits()`.
SHIPPED_LIMITS: dict[str, Limits] = {
    **{
        verb: Limits(tool_calls=150)
        for verb in ("describe", "design", "low-level-design", "code-review")
    },
    "code": Limits(time_cap_seconds=3600.0, tool_calls=400),
}


def limits_for(table: Mapping[str, Limits], verb: str | None) -> Limits:
    """The limits of `verb` in `table`, else the shipped ones."""
    verb = verb or "default"
    return table.get(verb) or SHIPPED_LIMITS.get(verb, Limits())


def size_for(
    table: Mapping[str, Limits], verb: str | None, key: str, default: int | None
) -> int | None:
    """The size limit `key` ("prompt_chars" or "read_chars") of `verb`: the value of its
    limits in `table` (MERIDIAN-25: a size is set for a verb or for its agent type), else
    `default`, the one value for all runs."""
    limits = table.get(verb or "default")
    return default if limits is None else getattr(limits, key)


#: The usage keys that are input of a run. Claude reports the cached part apart from
#: `input_tokens`; a backend that has no such key adds nothing.
_INPUT_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def over_token_cap(usage: Mapping[str, object], limits: Limits) -> str | None:
    """Why a run with the token `usage` so far must send no more turn, or None: the first
    cap of `limits` that the sum of its turns passes. The input is all the input: new,
    read from the cache and written to the cache."""

    def total(keys: Sequence[str]) -> float:
        values = (usage.get(key, 0) for key in keys)
        return sum(v for v in values if isinstance(v, int | float) and not isinstance(v, bool))

    for name, keys, cap in (
        ("input tokens", _INPUT_KEYS, limits.input_tokens),
        ("output tokens", ("output_tokens",), limits.output_tokens),
    ):
        if cap is not None and (used := total(keys)) > cap:
            return f"{used:g} {name} used, the cap is {cap}"
    return None


def governed(tools: "Sequence[EngineTool]", limits: Limits, verb: str | None) -> "list[EngineTool]":
    """`tools` for a session of `verb`, under its tool rules. Raises `ToolNotAllowed` when a
    tool is not in `limits.allowed_tools`: the run needs the tool, so it must refuse, not
    work without it. A tool with limits gets a handler that counts its calls, cuts a long
    result with a note, and stops a slow call. A tool with no rule is given as it is."""
    if limits.allowed_tools is not None:
        for tool in tools:
            if tool.name not in limits.allowed_tools:
                raise ToolNotAllowed(
                    f"{verb or 'the run'} needs the tool {tool.name}, and the configuration"
                    f" does not allow it (allowed_tools of {verb or 'default'})"
                )
    return [
        replace(tool, handler=_limited(tool, limits.tool_limits[tool.name]))
        if tool.name in limits.tool_limits
        else tool
        for tool in tools
    ]


def _limited(tool: "EngineTool", rule: ToolLimits):  # type: ignore[no-untyped-def]
    calls = 0

    async def handler(**arguments: object) -> str:
        nonlocal calls
        if rule.max_calls is not None and calls >= rule.max_calls:
            return (
                f"the limit of {rule.max_calls} calls of {tool.name} is reached; use what you have"
            )
        calls += 1
        try:
            result = await asyncio.wait_for(tool.handler(**arguments), rule.timeout_seconds)
        except TimeoutError:
            return f"the tool {tool.name} did not answer in {rule.timeout_seconds:g} seconds"
        if rule.result_chars is not None and len(result) > rule.result_chars:
            return f"{result[: rule.result_chars]}\n(cut at {rule.result_chars} of {len(result)} characters)"
        return result

    return handler


BUDGET_USED = "the read budget is used; write your answer now"


class ReadBudget:
    """The tool results of one run: `chars` characters (None: no limit), shared by every read
    tool. A result that would pass it, and every later one, is refused."""

    def __init__(self, chars: int | None = None) -> None:
        self._chars = chars
        self._used = 0
        self.reached = False

    def charge(self, text: str) -> bool:
        if self._chars is not None and (self.reached or self._used + len(text) > self._chars):
            self.reached = True
            return False
        self._used += len(text)
        return True


def fit(parts: Sequence[tuple[str, str | None]], budget: int | None) -> tuple[list[str], bool]:
    """Each part is `(full, reduced or None)`, in reduction order. Replace `full` by
    `reduced` part by part until the total length fits `budget`. Return the texts in input
    order and whether they fit. With no `budget` (None) nothing is reduced."""
    texts = [full for full, _ in parts]
    if budget is None:
        return texts, True
    total = sum(map(len, texts))
    for i, (_, reduced) in enumerate(parts):
        if total <= budget:
            break
        if reduced is not None:
            total += len(reduced) - len(texts[i])
            texts[i] = reduced
    return texts, total <= budget
