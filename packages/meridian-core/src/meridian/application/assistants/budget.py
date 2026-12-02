"""The prompt size rule: reduce parts, in order, until the prompt fits."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

DEFAULT_PROMPT_CHARS = 300_000
DEFAULT_READ_CHARS = 300_000
DEFAULT_TOOL_CALLS = 60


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


#: The shipped limits of the verbs that read much; every other verb has `Limits()`.
SHIPPED_LIMITS: dict[str, Limits] = {
    verb: Limits(tool_calls=150) for verb in ("describe", "design", "low-level-design")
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
