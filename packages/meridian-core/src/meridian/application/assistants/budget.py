"""The prompt size rule: reduce parts, in order, until the prompt fits."""

from collections.abc import Sequence

DEFAULT_PROMPT_CHARS = 300_000
DEFAULT_READ_CHARS = 300_000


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


def fit(parts: Sequence[tuple[str, str | None]], budget: int) -> tuple[list[str], bool]:
    """Each part is `(full, reduced or None)`, in reduction order. Replace `full` by
    `reduced` part by part until the total length fits `budget`. Return the texts in input
    order and whether they fit."""
    texts = [full for full, _ in parts]
    total = sum(map(len, texts))
    for i, (_, reduced) in enumerate(parts):
        if total <= budget:
            break
        if reduced is not None:
            total += len(reduced) - len(texts[i])
            texts[i] = reduced
    return texts, total <= budget
