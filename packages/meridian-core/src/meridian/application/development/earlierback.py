"""An earlier scenario whose test file has its old text again (MERIDIAN-294): when it is checked
again, and the finding when the product does not pass the old test. Pure: no store, no clone."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from meridian.application.development.earlierlinks import Link
from meridian.application.development.ports import EARLIER_TEST, NewFinding


@dataclass(frozen=True)
class Failing:
    link: Link
    output: str  # the end of the output of the old test, clean
    answer: str | None  # of the owner, about the same text


def _of(results: Sequence[Mapping[str, Any]], link: Link) -> list[Mapping[str, Any]]:
    """Those of `results` of an event that are about the text that `link` has now."""
    key = str(link.document_id), link.scenario, link.text_sha
    return [r for r in results if (r["document_id"], r["scenario"], r["text_sha"]) == key]


def unsettled(results: Sequence[Mapping[str, Any]], link: Link) -> bool:
    """`results`: of the last event."""
    return any(r["result"] not in ("held", "proves") for r in _of(results, link))


def new_rule_right(results: Sequence[Mapping[str, Any]], link: Link) -> bool:
    """The judge last read in the owner's answers that the new rule is right, so no agent gets the
    order to put the old one back. `results`: of all events, oldest first."""
    read = [r["owner"] for r in _of(results, link) if r.get("owner")]
    return read[-1:] == ["new_rule"]


def failing_finding(failing: Failing) -> NewFinding:
    """For the coder. `refused`: the owner answered, so the coder cannot dispute it."""
    link = failing.link
    detail: dict[str, object] = {
        "document_id": str(link.document_id), "scenario": link.scenario, "result": "fails",
    }  # fmt: skip
    first = f"The change breaks the scenario {link.scenario} of {link.title}."
    last = "Correct the product."
    if failing.answer is not None:
        first = f"The owner kept the scenario {link.scenario} of {link.title}."
        last = f"The owner answered: {failing.answer}\n{last}"
        detail["refused"] = True
    text = (
        f"{first} It says:\n{link.text}\nThe earlier test {link.name} in {link.path} is back, but"
        f" the product does not pass it:\n{failing.output}\n{last}"
    )
    return NewFinding(EARLIER_TEST, "important", text, path=link.path, detail=detail)
