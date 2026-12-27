"""The reader of the mutation testing report schema of the Stryker tools, for their adapters of the
planted bugs (MERIDIAN-240)."""

import json
import re
from collections.abc import Callable

from meridian.application.development.plantedbugs import NotDone
from meridian.application.development.plantedfindings import Bug, Result

_RESULTS: dict[str, Result] = {
    "Killed": "caught",
    "Timeout": "caught",
    "Survived": "not_caught",
    "NoCoverage": "no_test",
}
_TEXT = 120


def read_report(
    text: str, tool: str, path_of: Callable[[str], str], *, skip: re.Pattern[str] | None = None
) -> list[Bug]:
    """The bugs of a report. `path_of`: the path from the root of the clone for a path of the report.
    A bug that could not run and one on a line with `skip` are left out."""
    bugs = []
    try:
        for name, file in json.loads(text)["files"].items():
            source = file["source"].split("\n")
            for mutant in file["mutants"]:
                if (result := _RESULTS.get(mutant["status"])) is None:
                    continue
                start, end = mutant["location"]["start"], mutant["location"]["end"]
                line = int(start["line"])
                if skip and skip.search(source[line - 1]):
                    continue
                before = source[line - 1 : end["line"]]
                before[-1] = before[-1][: end["column"] - 1]
                before[0] = before[0][start["column"] - 1 :]
                old, new = _short("\n".join(before)), _short(mutant["replacement"])
                change = f"`{old}` was changed to `{new}`"
                bugs.append(Bug(path_of(name), line, change, result))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise NotDone("report", f"the report of {tool} cannot be read") from None
    return bugs


def _short(text: str) -> str:
    return " ".join(text.split())[:_TEXT]
