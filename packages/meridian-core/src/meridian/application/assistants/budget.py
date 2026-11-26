"""The prompt size rule: reduce parts, in order, until the prompt fits."""

from collections.abc import Sequence

DEFAULT_PROMPT_CHARS = 300_000
DEFAULT_READ_CHARS = 300_000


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
