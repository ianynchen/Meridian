"""Findings by code (pure, no git, no I/O): a diff that weakens the repo's checks, the quote
check of a reviewer finding against the head, and the merge of findings at one place."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from fnmatch import fnmatch
from typing import Literal

from meridian.application.development.ports import NewFinding

CONFIG_FILES: tuple[str, ...] = (
    "pyproject.toml", "ruff.toml", "setup.cfg", "tox.ini", ".coveragerc", "biome.json",
    "tsconfig.json", ".eslintrc*",
)  # fmt: skip
_SECTIONS = ("tool.ruff", "tool.pytest.ini_options", "tool.coverage", "tool.mypy")
#: Each change to these files is a finding: they set the rules of the checks or of the gate's scans.
_GUARDED_DOCS = ("CLAUDE.md", "AGENTS.md", ".gitleaks.toml", ".gitleaksignore", ".semgrepignore")
_SILENCES = re.compile(
    r"@pytest\.mark\.(skip|xfail)|pytest\.(skip|xfail)\(|#\s*noqa|#\s*type:\s*ignore"
    r"|eslint-disable|@ts-(ignore|nocheck)|\b(it|test|describe)\.skip\b|@unittest\.skip"
    r"|nosemgrep|gitleaks:allow"
)
_PY_TEST = re.compile(r"^\s*(?:async\s+)?def (test_\w+)")
_JS_TEST = re.compile(r"""^\s*(?:it|test)\((['"])(.+?)\1""")
_TEST_FILE = re.compile(
    r"(^|/)(test_[^/]*\.py|[^/]*_test\.py|[^/]*\.(test|spec)\.(js|ts|tsx|jsx))$"
)
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_Side = Literal["base", "head"]


def _is_config(path: str) -> bool:
    return any(fnmatch(path.rsplit("/", 1)[-1], p) for p in CONFIG_FILES)


def _is_test(path: str) -> bool:
    parts = path.split("/")
    return bool(_TEST_FILE.search(path)) or "tests" in parts[:-1] or "__tests__" in parts[:-1]


def _test_name(text: str) -> str | None:
    if m := _PY_TEST.match(text):
        return m[1]
    return m[2] if (m := _JS_TEST.match(text)) else None


def _parse(diff: str) -> list[tuple[str, bool, list[tuple[str, int, str]]]]:
    """(path, deleted, [(sign, line number, text)]) for each file of the diff."""
    files: list[tuple[str, bool, list[tuple[str, int, str]]]] = []
    old = new = 0
    in_hunk = False
    for raw in diff.splitlines():
        if raw.startswith("diff --git "):
            files.append((raw.rsplit(" b/", 1)[-1], False, []))
            in_hunk = False
        elif not files:
            continue
        elif raw.startswith("deleted file mode"):
            files[-1] = (files[-1][0], True, files[-1][2])
        elif m := _HUNK.match(raw):
            old, new, in_hunk = int(m[1]), int(m[2]), True
        elif in_hunk and raw[:1] == "-":
            files[-1][2].append(("-", old, raw[1:]))
            old += 1
        elif in_hunk and raw[:1] == "+":
            files[-1][2].append(("+", new, raw[1:]))
            new += 1
    return files


def _section(text: str, line: int) -> str:
    name = ""
    for t in text.splitlines()[:line]:
        if m := re.match(r"^\s*\[+([^\]]+)\]+", t):
            name = m[1].strip()
    return name


def weakened_checks(diff: str, text_at: Mapping[tuple[_Side, str], str]) -> list[NewFinding]:
    files = _parse(diff)
    added_tests = {
        nm for _, _, ls in files for s, _, t in ls if s == "+" and (nm := _test_name(t)) is not None
    }
    found: list[NewFinding] = []

    def add(path: str, scenario: str, line: int | None = None, quote: str | None = None) -> None:
        found.append(
            NewFinding("weakened-check", "important", scenario, path=path, line=line, quote=quote)
        )

    for path, deleted, ls in files:
        base = path.rsplit("/", 1)[-1]
        if ".github/workflows/" in f"/{path}" or base in _GUARDED_DOCS:
            if ls:
                s, n, t = ls[0]
                add(
                    path,
                    f"a change to {path} edits a file that sets the rules of the checks",
                    n if s == "+" else None,
                    t.strip() if s == "+" else None,
                )
            continue
        if deleted and _is_test(path):
            add(path, f"the test file {path} is deleted")
            continue
        for sign, n, text in ls:
            if _is_config(path):
                side: _Side = "head" if sign == "+" else "base"
                sec = _section(text_at.get((side, path), ""), n) if base == "pyproject.toml" else ""
                if base == "pyproject.toml" and not any(
                    sec == p or sec.startswith(p + ".") for p in _SECTIONS
                ):
                    continue
                where = f" in [{sec}]" if sec else ""
                add(
                    path,
                    f"a {'new' if sign == '+' else 'removed'} line in {path}{where} changes a check at {path}:{n}",
                    n,
                    text.strip(),
                )
            elif sign == "+" and _SILENCES.search(text):
                m = _SILENCES.search(text)
                assert m
                add(path, f'a new "{m[0].strip()}" silences a check at {path}:{n}', n, text.strip())
            elif (
                sign == "-"
                and _is_test(path)
                and (name := _test_name(text))
                and name not in added_tests
            ):
                add(path, f"the test {name} is deleted from {path}", n, text.strip())
    return found


def check_quotes(
    findings: Sequence[NewFinding], line_at: Callable[[str, int], str | None]
) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]:
    kept: list[NewFinding] = []
    dropped: list[tuple[NewFinding, str]] = []
    for f in findings:
        if f.path is None or f.line is None:
            kept.append(f)
        elif (text := line_at(f.path, f.line)) is None:
            dropped.append((f, f"{f.path}:{f.line} is not a line at the head"))
        elif f.quote is not None and f.quote.strip() != text.strip():
            dropped.append((f, f"the quote does not match {f.path}:{f.line}"))
        else:
            kept.append(f)
    return kept, dropped


def merge_same(findings: Sequence[NewFinding]) -> list[NewFinding]:
    out: dict[tuple[str | None, int | None, str], NewFinding] = {}
    for f in findings:
        if f.path is None or f.line is None:
            out[(None, len(out), "")] = f  # no place: never merged
            continue
        key = (f.path, f.line, f.source.split(":")[0])
        if (first := out.get(key)) is None:
            out[key] = f
        elif f.why:
            out[key] = replace(first, why="\n".join(x for x in (first.why, f.why) if x))
    return list(out.values())
