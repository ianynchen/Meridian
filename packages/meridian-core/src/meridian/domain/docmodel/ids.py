"""Id patterns to regular expressions.

A declaration writes an id pattern the way a human reads one — `REQ-{prefix}-NNN`,
`AC-{prefix}-NNN.N` — and this module is the one place that grammar is given
meaning: `{prefix}` is the document's prefix (or any valid prefix when none is
pinned), a bare run of `N` is that many digits, a trailing `.N` is a dot and one
or more digits, and everything else is literal. The `N` of `NFR` stays literal
because a digit run is only a run no letter touches.
"""

import re
from typing import Final

#: D1: two to eight characters, upper-case letters and digits, starting with a letter.
PREFIX_PATTERN: Final = r"[A-Z][A-Z0-9]{1,7}"

_PREFIX_RE: Final = re.compile(PREFIX_PATTERN)
_DOTTED_SUFFIX: Final = re.compile(r"\.\d+$", re.ASCII)
_DIGIT_RUN: Final = re.compile(r"\d+", re.ASCII)
# A run of N is a digit run only when no letter touches it, so the N of "NFR" stays literal.
_TOKENS: Final = re.compile(r"(\{prefix\}|\.N$|(?<![A-Za-z])N+(?![A-Za-z]))")


def is_prefix(value: str) -> bool:
    """Whether `value` is a well-formed document prefix (D1)."""
    return _PREFIX_RE.fullmatch(value) is not None


def id_regex(pattern: str, prefix: str | None) -> re.Pattern[str]:
    """Compile an id pattern against one prefix, or against any valid prefix."""
    out = []
    for part in _TOKENS.split(pattern):
        if part == "{prefix}":
            out.append(re.escape(prefix) if prefix is not None else PREFIX_PATTERN)
        elif part == ".N":
            out.append(r"\.\d+")
        elif part and set(part) == {"N"}:
            # the width or more: `format_id` writes item 100 of `NN` as 100 (MERIDIAN-124)
            out.append(rf"\d{{{len(part)},}}")
        else:
            out.append(re.escape(part))
    # re.ASCII: \d must mean [0-9]. Without it a fullwidth or Arabic-Indic digit
    # ("００１") satisfies \d and a malformed id passes every check clean.
    return re.compile("".join(out), re.ASCII)


def format_id(pattern: str, prefix: str, number: int, minor: int | None = None) -> str:
    """The id `pattern` gives item `number` (zero-padded to its run of N), and `minor`
    after the dot of a dotted pattern: `format_id("AC-{prefix}-NNN.N", "AB", 1, 2)` is
    `AC-AB-001.2`. `minor` is ignored by a pattern with no dot."""
    out = []
    for part in _TOKENS.split(pattern):
        if part == "{prefix}":
            out.append(prefix)
        elif part == ".N":
            out.append(f".{minor}")
        elif part and set(part) == {"N"}:
            out.append(str(number).zfill(len(part)))
        else:
            out.append(part)
    return "".join(out)


def stem(value: str) -> str | None:
    """The digits an id is numbered under: the last digit run, dotted suffix removed.

    `stem("AC-AB-001.2") == stem("REQ-AB-001") == "001"` is what lets the checks
    say a dotted id belongs to the item it references (R5). `None` when the id
    carries no digits.
    """
    runs = _DIGIT_RUN.findall(_DOTTED_SUFFIX.sub("", value))
    return runs[-1] if runs else None


#: The words of a type id that are abbreviations, as a reader writes them.
_ABBREVIATIONS: Final = {"prd": "PRD", "frd": "FRD", "tdd": "TDD"}


def type_name(type_id: str) -> str:
    """A document type id as a reader names it, as the web's `typeName` does: an abbreviation
    in capitals ("frd" -> "FRD", "low-level-tdd" -> "low-level TDD"), any other word as it is
    ("plan")."""
    head, _, last = type_id.rpartition("-")
    last = _ABBREVIATIONS.get(last, last)
    return f"{head} {last}" if head else last
