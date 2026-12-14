"""The parts of the PR review (MERIDIAN-174) that have no side effects: which lenses run, where
the diff changed, what the verifier's result does to the findings, the PR text for a prompt."""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from meridian.application.development.ports import NewFinding, PullText
from meridian.application.development.report import clean
from meridian.application.development.review import LENSES, VerifyEntry
from meridian.application.development.verdict import MARK

PR_TEXT_CHARS = 20000
_TAG = re.compile(r"</?untrusted_pull_request_text>")

# Lowercase substrings, wide on purpose: a false pick costs one lens session.
SECURITY_INPUT = (
    "pickle", "yaml.load", "deserializ", "argparse", "request.body", "request.form",
    "request.json", "formdata", "multipart", "upload", "req.body", "req.query", "req.params",
    "requestbody", "requestparam", "json.parse", "objectinputstream",
)  # fmt: skip
SECURITY_AUTH = ("auth", "login", "password", "permission", "session", "cookie", "jwt", "oauth")
SECURITY_SECRETS = ("secret", "token", "credential", "api_key", "apikey", "private_key")
SECURITY_SUBPROCESS = (
    "subprocess", "popen", "os.system", "exec(", "shell=", "child_process", "processbuilder",
    "spawn(", "execsync", "eval(",
)  # fmt: skip
SECURITY_FILES = (
    "open(", "path(", "os.path", "shutil", "path.of(", "paths.get(", "files.", "file(", "fs.",
    "path.join", "readfile", "writefile",
)  # fmt: skip
SECURITY_SQL = ("select", "insert", "update", "delete", "execute(", "cursor", ".sql")
DATA_PATHS = (
    "migration", "alembic/", "schema", ".sql", "prisma", "models.py", "models/", "entity",
    "entities",
)  # fmt: skip
CONCURRENCY_LINES = (
    "async", "await", "asyncio", "threading", "thread", "lock", "semaphore",
    "multiprocessing", "concurrent", "executor", "synchronized", "go func",
    "promise.all", "settimeout", "celery", "@shared_task", "cron", "setinterval",
    "completablefuture", "volatile", "atomic", "@scheduled", "@async", "taskgroup", "create_task",
)  # fmt: skip
_SECURITY = (
    SECURITY_INPUT + SECURITY_AUTH + SECURITY_SECRETS + SECURITY_SUBPROCESS + SECURITY_FILES
    + SECURITY_SQL
)  # fmt: skip


def _hits(texts: Sequence[str], patterns: Sequence[str]) -> bool:
    lowered = [t.lower() for t in texts]
    return any(p in t for t in lowered for p in patterns)


def pick_lenses(paths: Sequence[str], lines: Sequence[str], builds: Mapping[str, str]) -> list[str]:
    """The lenses that run, in `LENSES` order. `builds` maps an item id to its section id."""
    sections = set(builds.values())
    texts = [*paths, *lines]
    on = {
        "correctness": True,
        "spec": True,
        "security": "contract-details" in sections or _hits(texts, _SECURITY),
        "data": "data-model" in sections or _hits(paths, DATA_PATHS),
        "concurrency": _hits(lines, CONCURRENCY_LINES),
    }
    return [lens for lens in LENSES if on[lens]]


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def hunks(diff0: str) -> dict[str, list[tuple[int, int]]]:
    """The new-side line ranges of a `git diff -U0`, by path. A pure deletion holds no line."""
    out: dict[str, list[tuple[int, int]]] = {}
    path: str | None = None
    for row in diff0.splitlines():
        if row.startswith("diff --git "):
            path = None
        elif row.startswith("+++ "):
            path = row[4:].removeprefix("b/") if row != "+++ /dev/null" else None
        elif path and (m := _HUNK.match(row)):
            start, count = int(m[1]), int(m[2] if m[2] is not None else 1)
            if count:
                out.setdefault(path, []).append((start, start + count - 1))
    return out


def outside_hunks(f: NewFinding, ranges: Mapping[str, Sequence[tuple[int, int]]]) -> bool:
    """True when the finding's line is not in a changed range of its file."""
    if f.path is None or f.line is None:
        return True
    line = f.line
    return not any(a <= line <= b for a, b in ranges.get(f.path, ()))


def changed_lines(diff0: str) -> list[str]:
    """The added and removed lines of a diff, without the `+` or `-`."""
    out: list[str] = []
    in_hunk = False
    for row in diff0.splitlines():
        if row.startswith("diff --git "):
            in_hunk = False
        elif row.startswith("@@"):
            in_hunk = True
        elif in_hunk and row[:1] in ("+", "-"):
            out.append(row[1:])
    return out


def verify_text(findings: Sequence[tuple[str, NewFinding, bool]]) -> str:
    """The `$findings` of the verifier prompt: a JSON list."""
    return json.dumps(
        [
            {
                "id": id_,
                "lens": f.source.removeprefix("reviewer:"),
                "severity": f.severity,
                "path": f.path,
                "line": f.line,
                "quote": f.quote,
                "scenario": f.scenario,
                "why": f.why,
                "outside_hunks": outside,
            }
            for id_, f, outside in findings
        ],
        indent=2,
    )


def apply_verify(
    findings: Sequence[tuple[str, NewFinding]],
    entries: Mapping[str, VerifyEntry],
    duplicates: Sequence[Sequence[str]],
    clean: Callable[[str], str],
) -> tuple[list[tuple[str, NewFinding]], list[tuple[NewFinding, str]]]:
    """Split the findings into kept (with their ids) and dropped (with the reason), by the
    verifier's entries and duplicate groups. Unknown ids are ignored."""
    kept: dict[str, NewFinding] = {}
    dropped: dict[str, tuple[NewFinding, str]] = {}
    for id_, f in findings:
        e = entries.get(id_)
        if e is None:
            kept[id_] = replace(f, detail={**f.detail, "verify": "The verifier gave no entry"})
        elif e.decision == "drop":
            reason = clean(e.reason)
            dropped[id_] = (replace(f, detail={**f.detail, "dropped": reason}), reason)
        else:
            detail: dict[str, object] = {**f.detail, "verify": clean(e.reason)}
            if e.severity != f.severity:
                detail["lens_severity"] = f.severity
            kept[id_] = replace(f, severity=e.severity, detail=detail)
    for group in duplicates:
        live = [i for i in dict.fromkeys(group) if i in kept]
        for id_ in live[1:]:
            reason = f"Duplicate of {live[0]}"
            f = kept.pop(id_)
            dropped[id_] = (
                replace(f, detail={**f.detail, "dropped": reason, "duplicate_of": live[0]}),
                reason,
            )
    return (
        [(i, kept[i]) for i, _ in findings if i in kept],
        [dropped[i] for i, _ in findings if i in dropped],
    )


def pr_text(text: PullText, hide: tuple[str, ...]) -> str:
    """The PR text for `$pr_text`: no verdict comment, each line cleaned, no tag that could close
    the block, at most `PR_TEXT_CHARS`."""
    parts = [text.title, text.body, *(c for c in text.comments if MARK not in c)]
    out = "\n\n".join(
        "\n".join(clean(line, hide, limit=None, prose=True) for line in p.splitlines())
        for p in parts
    )
    while (cut := _TAG.sub("", out)) != out:  # a removal can join a new tag
        out = cut
    return out[:PR_TEXT_CHARS]
