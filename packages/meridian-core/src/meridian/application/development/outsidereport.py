"""The problems outside the task that an agent reports (MERIDIAN-296): out of its report, and the
checks by code that say which ones a run keeps (pure)."""

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Final

from meridian.application.development.findings import check_quotes, parse_diff
from meridian.application.development.ports import NewFinding

#: What a run keeps from its agents, from all its sessions.
MOST_PROBLEMS: Final = 3


def take_problems(
    report: Mapping[str, object],
) -> tuple[dict[str, object], list[NewFinding]]:
    """The report without its field `outside_problems`, and each entry of it as a finding."""
    rest = {k: v for k, v in report.items() if k != "outside_problems"}
    entries = report.get("outside_problems")
    return rest, [
        NewFinding(
            "coder", "pre_existing", str(e["problem"]), str(e["effect"]),
            path=str(e["path"]), line=int(e["line"]), quote=str(e["quote"]),
        )
        for e in (entries if isinstance(entries, list) else ())
        if str(e["problem"]).strip()
    ]  # fmt: skip


def added_lines(diff: str) -> set[tuple[str, int]]:
    """The path and the number of each line that `diff` adds."""
    return {(path, n) for path, _, lines in parse_diff(diff) for sign, n, _ in lines if sign == "+"}


def sort_problems(
    found: Sequence[NewFinding], *, line_at: Callable[[str, int], str | None],
    added: Collection[tuple[str, int]], known: Collection[str], left: int,
    key: Callable[[NewFinding], str],
) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]:  # fmt: skip
    """The problems that the run keeps, at most `left`, and the others with the reason. `added`:
    the lines that the run wrote; `known`: the keys that the run has or that the owner decided."""
    quoted, removed = check_quotes(found, line_at)
    kept: dict[str, NewFinding] = {}
    for f in quoted:
        k = key(f)
        if (f.path, f.line) in added:
            removed.append((f, f"the change of the run added {f.path}:{f.line}"))
        elif k in known:
            removed.append((f, "the run has this problem already, or the owner decided it"))
        elif k in kept:
            removed.append((f, "the report has this problem two times"))
        elif len(kept) >= left:
            removed.append((f, f"a run keeps at most {MOST_PROBLEMS} problems of its agents"))
        else:
            kept[k] = f
    return list(kept.values()), removed
