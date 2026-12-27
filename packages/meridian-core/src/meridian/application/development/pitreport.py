"""The report of PIT, for `pit.py` (MERIDIAN-268): XML in, bugs out (pure)."""

from dataclasses import dataclass
from xml.etree.ElementTree import Element, ParseError, XMLPullParser

from meridian.application.development.plantedbugs import NotDone
from meridian.application.development.plantedfindings import Result

_RESULTS: dict[str, Result] = {
    "KILLED": "caught",
    "TIMED_OUT": "caught",
    "MEMORY_ERROR": "caught",
    "SURVIVED": "not_caught",
    "NO_COVERAGE": "no_test",
}


@dataclass(frozen=True)
class Row:
    """One bug of a report. `key` is the same in the reports of two modules: the class, the line, the
    method, its descriptor, the mutator and the number of the instruction."""

    key: tuple[str, ...]
    package: str
    file: str  # only its name
    line: int
    text: str
    result: Result | None


def read_report(text: str, *, whole: bool) -> list[Row]:
    """The bugs of a report. PIT writes it in parts: when it is not whole, those before its end."""
    rows = []
    parser: XMLPullParser[Element] = XMLPullParser(["end"])
    try:
        parser.feed(text)
        if whole:
            parser.close()
        for event in parser.read_events():
            bug = event[-1]
            if not isinstance(bug, Element) or bug.tag != "mutation":
                continue
            text_of = {child.tag: child.text or "" for child in bug}
            name, line = text_of["mutatedClass"], text_of["lineNumber"]
            rows.append(
                Row(
                    key=(
                        name, line, *(text_of[x] for x in ("mutatedMethod", "methodDescription")),
                        text_of["mutator"], str(int(next(bug.iter("index")).text or "")),
                    ),
                    package=name.rpartition(".")[0],
                    file=text_of["sourceFile"],
                    line=int(line),
                    text=text_of["description"],
                    result=_RESULTS.get(bug.attrib["status"]),
                )
            )  # fmt: skip
    except (ParseError, ValueError, KeyError, StopIteration):
        raise NotDone("report", "the report of PIT cannot be read") from None
    return rows
