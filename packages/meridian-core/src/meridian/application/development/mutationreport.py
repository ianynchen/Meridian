"""The reader of the mutation testing report schema of the Stryker tools, for their adapters of the
planted bugs (MERIDIAN-240)."""

import json
from collections.abc import Callable
from dataclasses import dataclass

from meridian.application.development.plantedbugs import NotDone
from meridian.application.development.plantedfindings import Bug, Result

_RESULTS: dict[str, Result] = {
    "Killed": "caught",
    "Timeout": "caught",
    "Survived": "not_caught",
    "NoCoverage": "no_test",
}
_TEXT = 120


@dataclass(frozen=True)
class Mutant:
    """`text` is the first line of its code, and `column` starts at 1. `static`: the tool says that
    its code runs only once in a process."""

    bug: Bug
    text: str
    column: int
    last_line: int
    replacement: str
    static: bool


def read_report(text: str, tool: str, path_of: Callable[[str], str]) -> list[Mutant]:
    """The bugs of a report. `path_of`: the path from the root of the clone for a path of the report.
    A bug that could not run is left out."""
    mutants = []
    try:
        for name, file in json.loads(text)["files"].items():
            source = file["source"].split("\n")
            for mutant in file["mutants"]:
                if (result := _RESULTS.get(mutant["status"])) is None:
                    continue
                start, end = mutant["location"]["start"], mutant["location"]["end"]
                line = int(start["line"])
                before = source[line - 1 : end["line"]]
                before[-1] = before[-1][: end["column"] - 1]
                before[0] = before[0][start["column"] - 1 :]
                old, new = _short("\n".join(before)), _short(mutant["replacement"])
                change = f"`{old}` was changed to `{new}`"
                mutants.append(
                    Mutant(
                        Bug(path_of(name), line, change, result), source[line - 1],
                        start["column"], end["line"], mutant["replacement"],
                        mutant.get("static") is True,
                    )
                )  # fmt: skip
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise NotDone("report", f"the report of {tool} cannot be read") from None
    return mutants


def _short(text: str) -> str:
    return " ".join(text.split())[:_TEXT]
