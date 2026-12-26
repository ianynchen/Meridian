"""The documents that an improvement reviews (MERIDIAN-259): each case is one saved document with its
parents. The control cases have known defects, and ship with Meridian (`control/*.json`, written
by `evals/make_control_cases.py`)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal


@dataclass(frozen=True)
class SavedDocument:
    """A copy of one revision. `content` is a `StoredContent` as JSON; its link to a parent names
    the parent that it had. The two briefs are None for a document that has a parent."""

    doc_type: str
    title: str
    prefix: str
    brief_problem: str | None
    brief_proposal: str | None
    content: Mapping[str, object]


@dataclass(frozen=True)
class ReviewCase:
    """`documents`: the top document first, and the last one is reviewed. `defects`: the known
    defects of that one, each id with its text. `use`: a case to `learn` never gives a number of
    bad findings to the final check."""

    name: str
    documents: tuple[SavedDocument, ...]
    defects: Mapping[str, str]
    use: Literal["learn", "check"]


def control_cases() -> tuple[ReviewCase, ...]:
    """Each case that ships with Meridian, by name."""
    found = [
        json.loads(entry.read_text(encoding="utf-8"))
        for entry in files(__package__).joinpath("control").iterdir()
        if entry.name.endswith(".json")
    ]
    return tuple(
        ReviewCase(
            name=case["name"],
            documents=tuple(SavedDocument(**document) for document in case["documents"]),
            defects=case["defects"],
            use=case["use"],
        )
        for case in sorted(found, key=lambda case: str(case["name"]))
    )
