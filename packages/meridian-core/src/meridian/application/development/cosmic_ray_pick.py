"""Which bugs Cosmic Ray tries (MERIDIAN-240): one for each wanted line, in the order of the
targets. `cosmicray.py` copies this file next to the tool's session and runs it with the tool's
own Python, so it imports nothing of Meridian. Only `main` uses the tool."""

import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

_LOG = re.compile(r"(?i)\b_*(log|logger|logging)\.\w+\(")
_LEFT_OUT = re.compile(r"BitOr|RemoveDecorator|ReplaceComparisonOperator_.*Is(Not)?(_|$)")
#: The first that matches the operator's name is its place on a line. The edge of a comparison
#: (`<=` to `<`) is before the other comparisons: tests miss it most easily.
_ORDER = tuple(
    re.compile(x)
    for x in (
        r"ReplaceComparisonOperator_(Lt_LtE|LtE_Lt|Gt_GtE|GtE_Gt)$",
        r"ReplaceComparisonOperator_",
        r"ReplaceAndWithOr|ReplaceOrWithAnd|ReplaceUnaryOperator_Delete_Not",
        r"AddNot",
        r"NumberReplacer|ReplaceTrueWithFalse|ReplaceFalseWithTrue",
        r"",
    )
)


def is_log(line: str) -> bool:
    return bool(_LOG.search(line))


def pick(
    bugs: Sequence[tuple[str, str, int]], targets: Sequence[tuple[str, Sequence[int]]], most: int
) -> tuple[list[list[int]], bool]:
    """The places in `bugs` (operator, path, line) of those to try, one group for each target that
    has any, and whether `most` cut the end."""

    def order(n: int) -> tuple[int, str, int]:
        name = bugs[n][0]
        return next(i for i, x in enumerate(_ORDER) if x.search(name)), name, n

    best: dict[tuple[str, int], int] = {}
    for n in sorted(range(len(bugs)), key=order, reverse=True):
        if not _LEFT_OUT.search(bugs[n][0]):
            best[bugs[n][1:]] = n
    groups = [[best[path, n] for n in lines if (path, n) in best] for path, lines in targets]
    kept, left = [], most
    for group in groups:
        kept.append(group[:left])
        left -= len(kept[-1])
    return [group for group in kept if group], sum(map(len, groups)) > most


def main(session: str, wanted: str) -> None:
    """From the session with all the bugs, a session `pick-<n>.sqlite` for each group. The tool
    takes the bugs of one session in a random order, so the order of the targets needs one each."""
    from cosmic_ray.work_db import WorkDB, use_db  # type: ignore[import-not-found]

    given = json.loads(Path(wanted).read_text())
    targets = []
    for path, lines in given["targets"]:
        text = Path(path).read_text(encoding="utf-8", errors="replace").split("\n")
        targets.append((path, [n for n in lines if not is_log(text[n - 1])]))
    with use_db(session, WorkDB.Mode.open) as db:
        # each item has one mutation; a fixed order, because the session gives none
        items = sorted(
            db.work_items,
            key=lambda x: (x.mutations[0].start_pos, x.mutations[0].occurrence),
        )
    specs = [x.mutations[0] for x in items]
    groups, cut = pick(
        [(s.operator_name, str(s.module_path), s.start_pos[0]) for s in specs],
        targets,
        given["most"],
    )
    out = Path(session).parent
    for i, group in enumerate(groups):
        with use_db(str(out / f"pick-{i}.sqlite")) as db:
            db.add_work_items([items[n] for n in group])
    (out / "picked.json").write_text(json.dumps({"sessions": len(groups), "cut": cut}))


if __name__ == "__main__":
    main(*sys.argv[1:])
