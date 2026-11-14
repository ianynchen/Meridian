"""The markdown normalizer and paragraph splitting (spec §2)."""

import re
from typing import Final

from meridian.domain.docmodel import Normalization, NormalizationRule

_OPEN: Final = "\ue000"
_CLOSE: Final = "\ue001"
# Spans that pass through verbatim: code spans, a link's `](url)` part, bare urls,
# and any sentinel already in the input (stashed like the rest, so it can never
# be mistaken for a placeholder on restore).
_PROTECTED: Final = re.compile(
    r"(`+)(?!`).*?(?<!`)\1(?!`)|\]\([^)\s]*\)|https?://\S*[^\s*_~.,;:!?)\]]|[\ue000\ue001]",
    re.DOTALL,
)
_PLACEHOLDER: Final = re.compile(f"{_OPEN}(\\d+){_CLOSE}")

# Applied in this fixed order whatever order the declaration lists them in,
# so the output never depends on declaration order. Underscore forms need a
# non-word edge so `snake_case_name` survives.
_RULES: Final[tuple[tuple[NormalizationRule, tuple[re.Pattern[str], ...]], ...]] = (
    ("strikethrough", (re.compile(r"~~(?=\S)(.+?)(?<=\S)~~", re.DOTALL),)),
    (
        "strong",
        (
            re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.DOTALL),
            re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", re.DOTALL),
        ),
    ),
    (
        "emphasis",
        (
            re.compile(r"\*(?=\S)([^*]+?)(?<=\S)\*"),
            re.compile(r"(?<!\w)_(?=\S)([^_]+?)(?<=\S)_(?!\w)"),
        ),
    ),
)
_WHITESPACE: Final = re.compile(r"\s+")
_BLANK_LINES: Final = re.compile(r"\n\s*\n")


def normalize_markdown(markdown: str, rules: Normalization) -> str:
    """Return the content identity of `markdown` under the declared `rules`.

    Code spans, link targets and bare urls are kept verbatim. Outside them each
    rule in `rules.strip` removes its paired markers, keeping the text between;
    whitespace runs collapse to one space and the ends are stripped. Pure,
    deterministic and idempotent: stripping repeats until nothing changes.
    """
    kept: list[str] = []

    def protect(match: re.Match[str]) -> str:
        kept.append(match.group())
        return f"{_OPEN}{len(kept) - 1}{_CLOSE}"

    text = _PROTECTED.sub(protect, markdown)
    selected = set(rules.strip)
    previous = None
    while previous != text:
        previous = text
        for rule, patterns in _RULES:
            if rule in selected:
                for pattern in patterns:
                    text = pattern.sub(r"\1", text)
    text = _WHITESPACE.sub(" ", text).strip()
    return _PLACEHOLDER.sub(lambda m: kept[int(m.group(1))], text)


def split_paragraphs(markdown: str) -> list[str]:
    """Split on blank lines into stripped paragraphs, dropping empty ones."""
    return [p.strip() for p in _BLANK_LINES.split(markdown) if p.strip()]
