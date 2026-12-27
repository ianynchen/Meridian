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
_INLINE_FUN = re.compile(r"\binline\s+(?:\w+\s+)*fun\s[^(\n]*?(\w+)`?\s*\(")
_INLINE_VAL = re.compile(r"\binline\s+(?:\w+\s+)*va[lr]\s[^:=\n]*?(\w+)\s*(?::|=|get\b)")
_INLINE_GET = re.compile(r"\binline\s+get\b")
_IS_INLINE = "the compiler copies the code of an `inline` function to each call"

#: Checks for null, for `lateinit` and for the state of a `suspend fun`. `a == b` is a call in
#: `Intrinsics` too, but one with a result, so PIT does not remove it.
_CHECK = re.compile(r"removed call to kotlin/(?:jvm/internal/Intrinsics|ResultKt)::")
_ON_FAILURE = "removed call to kotlin/ResultKt::throwOnFailure"
_NULL = "replaced return value with null"
_RETURN = re.compile(r"replaced .*\breturn\b")
_SUSPEND = "Lkotlin/coroutines/Continuation;)Ljava/lang/Object;"
#: The first line of a type, which can be the one of its annotation.
_TYPE_LINE = re.compile(r"\b(?:class|interface|object)\b|^\s*@")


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
        inline = {m[1] for m in _INLINE_FUN.finditer(text)}
        inline |= {f"get{m[1][0].upper()}{m[1][1:]}" for m in _INLINE_VAL.finditer(text)}
        found = {}
        for row in rows:
            if row.result == "caught":
                continue
            line = lines[row.line - 1]
            if _made(row, text, lines, rows):
                found[row.key] = ""
            elif row.result == "no_test" and (_in(row, inline) or _INLINE_GET.search(line)):
                found[row.key] = _IS_INLINE
        return found


def _in(row: Row, functions: set[str]) -> bool:
    """Also in a lambda or an object of the function: `x$lambda$0`, or `invoke` of `PriceKt$x$1`."""
    name, _, method, *_ = row.key
    return bool(functions & {re.split(r"[$-]", method)[0], *name.split("$")[1:-1]})


def _made(row: Row, text: str, lines: Sequence[str], rows: Sequence[Row]) -> bool:
    """Is it in code that the compiler makes? `rows`: all bugs of the file."""
    name, _, method, descriptor, _, index = row.key
    line = lines[row.line - 1]
    if _CHECK.match(row.text):
        return True
    own = [r for r in rows if r.key[:4] == row.key[:4]]  # those of the method on this line
    if row.text.startswith(_NULL) and (
        descriptor.endswith(")Lkotlin/Unit;")
        or any(r.text.startswith(_ON_FAILURE) for r in own)
        or (method == "invokeSuspend" and line.lstrip().startswith("}"))
        or (descriptor.endswith(_SUSPEND) and _gives_unit(text, lines, row.line, method))
    ):
        return True
    # `if (result == COROUTINE_SUSPENDED) return result`: no code of a person has the return as the
    # next instruction
    if row.text == "negated conditional" and descriptor.endswith(_SUSPEND):
        return any(r.text.startswith(_NULL) and r.key[5] == str(int(index) + 1) for r in own)
    if row.result != "no_test" or not _RETURN.match(row.text):
        return False
    # the same code has a second method, and the tests call only one of the two
    twins = {(name, f"{method}-impl")}
    if name.endswith("$DefaultImpls"):
        twins.add((name.removesuffix("$DefaultImpls"), method))
    if any((r.key[0], r.key[2]) in twins for r in rows if r is not row):
        return True
    here = re.search(rf"\bfun\b.*\b{re.escape(method)}`?\s*\(", line)
    if here and "@JvmOverloads" in text:  # one with fewer parameters, for Java
        same = [r.key[3] for r in rows if (r.key[0], r.key[2]) == (name, method)]
        return len(descriptor) < max(map(len, same))
    if m := re.match(r"(?:get(?=[^$-])|(?=is[^$-]))([^$-]+)", method):  # the getter of a property
        prop = rf"\bva[lr]\s+`?(?i:{re.escape(m[1][0])}){re.escape(m[1][1:])}\b"
        if re.search(prop, line) and not re.search(r"\bget\s*\(", line):
            return True
    # a method of an interface with code, which each class gets
    return bool(re.fullmatch(r"\w+", method) and _TYPE_LINE.search(line) and not here)


def _gives_unit(text: str, lines: Sequence[str], line: int, method: str) -> bool:
    """Does the function of this line give no result? It has `{` or `: Unit` after its parameters."""
    name = re.escape(re.split(r"[$-]", method)[0])
    end = sum(len(x) + 1 for x in lines[:line])
    starts = [m.end() for m in re.finditer(rf"\bfun\s[^(]*?\b{name}`?\s*\(", text[:end])]
    if not starts:
        return False
    depth, i = 1, starts[-1]
    while depth and i < len(text):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        i += 1
    return bool(re.match(r"\s*(?:\{|:\s*Unit\b)", text[i:]))
