"""The markdown normalizer and paragraph splitting (spec §2).

Every scan here is linear in the block (one hostile paragraph must not stall the
service): code spans, link targets, bare urls and the paired strong/strikethrough
markers are found by single left-to-right scans over precomputed candidate
positions instead of lazy `.*?` regexes, which rescanned the rest of the block for
every unclosed opener. Each scanner reproduces the regex it replaced exactly
(leftmost match, lazy closer, the same edge rules), so content identity did not move.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from typing import Final

from meridian.domain.docmodel import Normalization, NormalizationRule

#: The longest block (or field value) the normalizer accepts, in characters. A paragraph
#: of this size is several pages; the bound keeps the worst case of the fixed-point
#: iteration (deeply nested markers peel one level per pass) small.
MAX_BLOCK_LENGTH: Final = 10_000

#: The most strip passes one normalization may take, counted across both fixed-point
#: loops. Same-marker nesting peels one level per pass, so without a cap a block nested
#: thousands deep costs thousands of passes; real prose nests two or three deep and
#: finishes in a handful, so the cap never moves its identity.
MAX_STRIP_PASSES: Final = 32


class MarkersTooDeep(ValueError):
    """The markdown nests markers deeper than `MAX_STRIP_PASSES` strip passes can peel."""


_OPEN: Final = "\ue000"
_CLOSE: Final = "\ue001"
_PLACEHOLDER: Final = re.compile(f"{_OPEN}(\\d+){_CLOSE}")
# Where a verbatim span can start: a code span, a link's `](url)` part, a bare url, and
# any sentinel already in the input (stashed like the rest, so it can never be mistaken
# for a placeholder on restore).
_CANDIDATE: Final = re.compile(r"`|\]\(|https?://|[\ue000\ue001]")
_BACKTICKS: Final = re.compile(r"`+")
_LINK_STOP: Final = re.compile(r"[)\s]")
_SPACE: Final = re.compile(r"\s")
_URL_BAD_END: Final = frozenset("*_~.,;:!?)]")


def _is_word(char: str) -> bool:
    """`re`'s `\\w` for one character."""
    return char.isalnum() or char == "_"


def _strip_paired(text: str, marker: str, *, word_edges: bool) -> str:
    """Replace `marker(?=\\S)(.+?)(?<=\\S)marker` (DOTALL) by its inside, left to right.

    With `word_edges` the opener needs a non-word character (or the start) before it and
    the closer one (or the end) after it -- the `(?<!\\w)`/`(?!\\w)` of the underscore
    form. Closers are precomputed, so an unclosed opener costs a bisect, not a rescan.
    """
    if marker not in text:
        return text
    width = len(marker)
    end = len(text)
    at = [m.start() for m in re.finditer(f"(?={re.escape(marker)})", text)]
    closers = [
        e
        for e in at
        if e > 0
        and not text[e - 1].isspace()
        and not (word_edges and e + width < end and _is_word(text[e + width]))
    ]
    out: list[str] = []
    pos = 0
    for opener in at:
        if opener < pos or opener + width >= end or text[opener + width].isspace():
            continue
        if word_edges and opener > 0 and _is_word(text[opener - 1]):
            continue
        found = bisect_left(closers, opener + width + 1)
        if found == len(closers):
            break  # no closer after this opener, so none after any later one either
        close = closers[found]
        out.append(text[pos:opener])
        out.append(text[opener + width : close])
        pos = close + width
    out.append(text[pos:])
    return "".join(out)


def _strip_with(pattern: re.Pattern[str]) -> Callable[[str], str]:
    """A rule whose pattern is already linear: the inside excludes the marker itself."""
    return lambda text: pattern.sub(r"\1", text)


# Applied in this fixed order whatever order the declaration lists them in,
# so the output never depends on declaration order. Underscore forms need a
# non-word edge so `snake_case_name` survives.
_RULES: Final[tuple[tuple[NormalizationRule, tuple[Callable[[str], str], ...]], ...]] = (
    ("strikethrough", (lambda text: _strip_paired(text, "~~", word_edges=False),)),
    (
        "strong",
        (
            lambda text: _strip_paired(text, "**", word_edges=False),
            lambda text: _strip_paired(text, "__", word_edges=True),
        ),
    ),
    (
        "emphasis",
        (
            _strip_with(re.compile(r"\*(?=\S)([^*]+?)(?<=\S)\*")),
            _strip_with(re.compile(r"(?<!\w)_(?=\S)([^_]+?)(?<=\S)_(?!\w)")),
        ),
    ),
)
_WHITESPACE: Final = re.compile(r"\s+")
_BLANK_LINES: Final = re.compile(r"\n\s*\n")


def _protect(markdown: str, kept: list[str]) -> str:
    """Stash every verbatim span in `kept`, leaving a numbered placeholder.

    The spans, leftmost first: a code span is a backtick run (or the tail of one, after
    the whole run failed to open) closed by the next run of exactly its length; a link
    target is `](` up to a `)` with no whitespace in between; a bare url is `http(s)://`
    to the last character of its non-space run that is not trailing punctuation or a
    marker; a sentinel is itself.
    """
    runs = [m.span() for m in _BACKTICKS.finditer(markdown)]
    run_starts = [start for start, _ in runs]
    starts_by_length: dict[int, list[int]] = {}
    for start, finish in runs:
        starts_by_length.setdefault(finish - start, []).append(start)
    # Scans only move right, so the next link stop and the current non-space run's
    # last url character are computed once and reused until passed.
    link_stop = -1
    url_run_end = -1
    url_last = -1
    out: list[str] = []
    pos = search = 0
    while (candidate := _CANDIDATE.search(markdown, search)) is not None:
        start = candidate.start()
        token = candidate.group()
        span_end: int | None = None
        if token == "`":
            run_end = runs[bisect_right(run_starts, start) - 1][1]
            width = run_end - start
            closers = starts_by_length.get(width, [])
            found = bisect_left(closers, run_end)
            if found < len(closers):
                span_end = closers[found] + width
        elif token == "](":
            if link_stop < start + 2:
                stop = _LINK_STOP.search(markdown, start + 2)
                link_stop = stop.start() if stop is not None else len(markdown)
            if link_stop < len(markdown) and markdown[link_stop] == ")":
                span_end = link_stop + 1
        elif token.startswith("http"):
            if url_run_end <= start:
                space = _SPACE.search(markdown, start)
                url_run_end = space.start() if space is not None else len(markdown)
                url_last = url_run_end - 1
                while url_last >= start and markdown[url_last] in _URL_BAD_END:
                    url_last -= 1
            if url_last >= start + len(token):
                span_end = url_last + 1
        else:
            span_end = start + 1
        if span_end is None:
            search = start + 1
            continue
        out.append(markdown[pos:start])
        kept.append(markdown[start:span_end])
        out.append(f"{_OPEN}{len(kept) - 1}{_CLOSE}")
        pos = search = span_end
    out.append(markdown[pos:])
    return "".join(out)


def _normalize_once(markdown: str, rules: Normalization, passes: int) -> tuple[str, int]:
    """One protect-strip-restore, given the strip passes already spent; returns the text
    and the passes spent so far. Raises `MarkersTooDeep` past `MAX_STRIP_PASSES`."""
    kept: list[str] = []
    text = _protect(markdown, kept)
    selected = set(rules.strip)
    previous = None
    while previous != text:
        if passes == MAX_STRIP_PASSES:
            raise MarkersTooDeep("markers nested too deeply")
        passes += 1
        previous = text
        for rule, strips in _RULES:
            if rule in selected:
                for strip in strips:
                    text = strip(text)
    text = _WHITESPACE.sub(" ", text).strip()
    return _PLACEHOLDER.sub(lambda m: kept[int(m.group(1))], text), passes


def normalize_markdown(markdown: str, rules: Normalization) -> str:
    """Return the content identity of `markdown` under the declared `rules`.

    Code spans, link targets and bare urls are kept verbatim. Outside them each
    rule in `rules.strip` removes its paired markers, keeping the text between;
    whitespace runs collapse to one space and the ends are stripped. Pure,
    deterministic and idempotent: stripping a marker can re-pair the backticks
    around it into a different code span, so protect-and-strip repeats until the
    text is a fixed point (each pass that changes anything shortens the text or
    turns a non-space whitespace character into a space, so it terminates).

    Raises `ValueError` for input longer than `MAX_BLOCK_LENGTH`, and `MarkersTooDeep` (a
    `ValueError`) when reaching the fixed point takes more than `MAX_STRIP_PASSES`.
    """
    if len(markdown) > MAX_BLOCK_LENGTH:
        raise ValueError(f"a block of {len(markdown)} characters is longer than {MAX_BLOCK_LENGTH}")
    text, passes = _normalize_once(markdown, rules, 0)
    while True:
        again, passes = _normalize_once(text, rules, passes)
        if again == text:
            return text
        text = again


def split_paragraphs(markdown: str) -> list[str]:
    """Split on blank lines into stripped paragraphs, dropping empty ones."""
    return [p.strip() for p in _BLANK_LINES.split(markdown) if p.strip()]
