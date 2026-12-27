"""What the Kotlin files say, for `pit.py` (MERIDIAN-269): their package, their types, if a tool
made them, and which bugs are only in code that the compiler makes (pure)."""

import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath

from meridian.application.development.javasource import GENERATED
from meridian.application.development.pitreport import Row

_PACKAGE = re.compile(r"^[ \t]*package[ \t]+([\w.`]+)[ \t\r]*(?:;|/[/*]|$)", re.MULTILINE)
#: Also a word of a comment: a name with no class does nothing.
_TYPE = re.compile(r"\b(?:class|interface|object)\s+(\w+)")
_JVM_NAME = re.compile(r"""^@file:.*\bJvmName\(\s*"([^"]+)"\s*\)""", re.MULTILINE)
_MULTIFILE = re.compile(r"^@file:.*\bJvmMultifileClass\b", re.MULTILINE)
_IS_INLINE = "the compiler copies the code of an `inline` function to each call"

#: Checks for null and for `lateinit`, and the end of `use`. `a == b` is a call in `Intrinsics` too,
#: but one with a result, so PIT does not remove it.
_CHECK = re.compile(
    r"removed call to kotlin/(?:jvm/internal/Intrinsics::|.*CloseableKt::closeFinally)"
)
_ON_FAILURE = "removed call to kotlin/ResultKt::throwOnFailure"
_UNLOCK = "Lock::unlock"
_NOT = "negated conditional"
_NULL = "replaced return value with null"
_RETURN = re.compile(r"replaced .*\breturn\b")
_SUSPEND = "Lkotlin/coroutines/Continuation;)Ljava/lang/Object;"
_LAMBDA = "invokeSuspend"


class KotlinSource:
    language = "kotlin"

    def takes(self, path: str) -> bool:
        return path.endswith(".kt")

    def generated(self, text: str) -> bool:
        return bool(GENERATED.search(text))

    def package(self, text: str) -> str:
        return m[1].replace("`", "") if (m := _PACKAGE.search(text)) else ""

    def types(self, path: str, text: str) -> list[str]:
        """The first one has the functions and the properties that are in no type."""
        stem = re.sub(r"\W", "_", PurePosixPath(path).stem)
        top = f"{'_' if stem[0].isdigit() else ''}{stem[0].upper()}{stem[1:]}Kt"
        if name := _JVM_NAME.search(text):
            top = f"{name[1]}__{top}" if _MULTIFILE.search(text) else name[1]
        return list(dict.fromkeys([top, *_TYPE.findall(text)]))

    def not_real(self, text: str, rows: Sequence[Row]) -> Mapping[tuple[str, ...], str]:
        lines = text.split("\n")
        found = {}
        for row in rows:
            if row.result == "caught":
                continue
            if _made(row, text, lines, rows):
                found[row.key] = ""
            elif row.result == "no_test" and _inline(row, text, lines):
                found[row.key] = _IS_INLINE
        return found


def _inline(row: Row, text: str, lines: Sequence[str]) -> bool:
    """Is it in an `inline` function or getter, also in a lambda or an object there: `x$lambda$0`, or
    `invoke` of `PriceKt$x$1`?"""
    name, _, method, *_ = row.key
    if re.search(r"\binline\s+get\b", lines[row.line - 1]):
        return True
    for word in {_simple(method), *name.split("$")[1:-1]}:
        starts = [f for f in [_function(text, lines, row.line, word)] if f]
        if word.startswith("get") and word != "get":
            prop = rf"\bva[lr]\s[^:=\n]*?\b{_first(word[3:])}\b"
            starts += re.finditer(prop, _until(text, lines, row.line))
        if starts:
            start = max(m.start() for m in starts)
            if re.search(r"\binline\b", text[text.rfind("\n", 0, start) + 1 : start]):
                return True
    return False


def _made(row: Row, text: str, lines: Sequence[str], rows: Sequence[Row]) -> bool:
    """Is it in code that the compiler makes? `rows`: all bugs of the file."""
    line = lines[row.line - 1]
    if row.key[0].endswith("$$serializer") or _CHECK.match(row.text):
        return True
    if row.text.endswith(_UNLOCK) and "withLock" in line:
        return True
    if row.text.startswith(_NULL) and row.key[3].endswith(")Lkotlin/Unit;"):
        return True
    if (row.key[2] == _LAMBDA or row.key[3].endswith(_SUSPEND)) and _state(row, text, lines, rows):
        return True
    return (
        row.result == "no_test"
        and bool(_RETURN.match(row.text))
        and (_second(row, text, line, rows) or _getter(row, line) or _of_interface(row, line))
    )


def _state(row: Row, text: str, lines: Sequence[str], rows: Sequence[Row]) -> bool:
    """In a coroutine: the code that stops it and goes on with it, and the `Unit` that it gives."""

    def of_state(r: Row) -> bool:
        # `getOrThrow` has the same call
        return r.text.startswith(_ON_FAILURE) and "getOrThrow" not in lines[r.line - 1]

    own = [r for r in rows if (r.key[0], r.key[2:4]) == (row.key[0], row.key[2:4])]
    # the compiler puts the code that goes on with it on the first line
    first = {r.line for r in own if of_state(r)}
    nulls = {int(r.key[5]): r.line for r in own if r.text.startswith(_NULL)}
    if row.text == _NOT:
        # `if (result == COROUTINE_SUSPENDED) return result`: the return is the next instruction, or
        # after the first stop the one of the first line. No code of a person has that.
        i = int(row.key[5])
        return row.result == "not_caught" and (i + 1 in nulls or nulls.get(i + 4) in first)
    if not row.text.startswith(_NULL):
        return of_state(row)
    has_check = any(r.text == _NOT and int(r.key[5]) + 1 in nulls for r in own)
    # a function that gives `Unit`, or one that gives the result of its last call: that return is of
    # a person, and has no test when the test stops at the call
    with_result = re.match(r"\s*:\s*(?!Unit\b)", _after(row, text, lines))
    if has_check and (row.result == "no_test" or not with_result):
        return True
    if row.key[2] == _LAMBDA:
        return row.line in first or lines[row.line - 1].lstrip().startswith("}")
    return (row.line in first and row.result == "no_test") or _gives_unit(row, text, lines)


def _second(row: Row, text: str, line: str, rows: Sequence[Row]) -> bool:
    """Is it one of two methods with the same code, of which the tests call only the other?"""
    name, _, method, descriptor, *_ = row.key
    twins = {(name, f"{method}-impl")}
    if name.endswith("$DefaultImpls"):
        twins.add((name.removesuffix("$DefaultImpls"), method))
    if any((r.key[0], r.key[2]) in twins for r in rows):
        return True
    if "@JvmStatic" in text and any(
        r.key[2:4] == (method, descriptor) and re.fullmatch(rf"{re.escape(name)}\$\w+", r.key[0])
        for r in rows
    ):
        return True  # the method of the companion, which can have a name
    if "@JvmOverloads" not in text or not _starts(method, line):
        return False
    # one with fewer parameters, for Java
    same = [r.key[3] for r in rows if (r.key[0], r.key[2]) == (name, method)]
    return len(descriptor) < max(map(len, same))


def _getter(row: Row, line: str) -> bool:
    """Is it the getter of a property that has none in the source?"""
    method = _simple(row.key[2])
    if not re.match(r"get.|is", method):
        return False
    prop = rf"\bva[lr]\s+`?{_first(method.removeprefix('get'))}\b"
    return bool(re.search(prop, line)) and not re.search(r"\bget\s*\(", line)


def _of_interface(row: Row, line: str) -> bool:
    """Is it a method of an interface with code, which each of its classes gets? It is on the first
    line of the class, which can be the one of its annotation."""
    name, _, method, *_ = row.key
    of = re.split(r"[.$]", name.removesuffix("$DefaultImpls"))[-1]
    start = rf"^\s*@|\b(?:class|interface|object)\s+`?{of}\b"
    if of == "Companion" or of.isdigit():  # with no name
        start += r"|\bobject\s*:"
    return bool(re.fullmatch(r"\w+", method) and re.search(start, line)) and not _starts(
        method, line
    )


def _gives_unit(row: Row, text: str, lines: Sequence[str]) -> bool:
    """Does the function give no result? It has `{` or `: Unit` after its parameters."""
    return bool(re.match(r"\s*(?:\{|:\s*Unit\b)", _after(row, text, lines)))


def _after(row: Row, text: str, lines: Sequence[str]) -> str:
    """The text after the parameters of the function; empty for a lambda."""
    start = _function(text, lines, row.line, _simple(row.key[2]))
    if not start:
        return ""
    depth, i = 1, start.end()
    while depth and i < len(text):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        i += 1
    return text[i:]


def _function(text: str, lines: Sequence[str], line: int, name: str) -> re.Match[str] | None:
    """The last start of a function with this name, down to this line."""
    pattern = rf"\bfun\s[^(]*?\b{re.escape(name)}`?\s*\("
    return max(
        re.finditer(pattern, _until(text, lines, line)), key=lambda m: m.start(), default=None
    )


def _until(text: str, lines: Sequence[str], line: int) -> str:
    return text[: sum(len(x) + 1 for x in lines[:line])]


def _starts(method: str, line: str) -> bool:
    return bool(re.search(rf"\bfun\b.*\b{re.escape(method)}`?\s*\(", line))


def _simple(method: str) -> str:
    """With no `$core` of `internal`, `$lambda$0`, or `-impl` of a value class."""
    return re.split(r"[$-]", method)[0]


def _first(name: str) -> str:
    """A pattern for the name of a property: `getName` is of `name`."""
    return f"(?i:{re.escape(name[0])}){re.escape(name[1:])}"
