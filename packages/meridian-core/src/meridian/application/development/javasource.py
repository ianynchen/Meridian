"""What the Java files say, for `pit.py` (MERIDIAN-268): their package, their types, and if a tool
made them (pure)."""

import re
from collections.abc import Mapping, Sequence

from meridian.application.development.pitreport import Row

_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
#: Also a word of a comment: a name with no class does nothing.
_TYPE = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)")
#: An annotation or a comment of the file, so with no space before it. Also for Kotlin.
GENERATED = re.compile(
    r"^@(?:file:)?(?:\w+\.)*\w*Generated\b|^(?://|/?\*|\s\*).*\b(?:DO NOT EDIT|@generated)\b"
    r"|^(?://|/?\*|\s\*)\s*Generated (?:by|from)\b",
    re.MULTILINE,
)


class JavaSource:
    language = "java"

    def takes(self, path: str) -> bool:
        return path.endswith(".java") and not path.endswith("-info.java")

    def generated(self, text: str) -> bool:
        return bool(GENERATED.search(text))

    def package(self, text: str) -> str:
        return m[1] if (m := _PACKAGE.search(text)) else ""

    def types(self, path: str, text: str) -> list[str]:
        return list(dict.fromkeys(_TYPE.findall(text)))

    def not_real(self, text: str, rows: Sequence[Row]) -> Mapping[tuple[str, ...], str]:
        return {}
