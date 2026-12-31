"""An earlier scenario whose test is right and whose product is not (MERIDIAN-294): when it is
checked again, when the owner's answer counts, and the finding. Pure: no store, no clone."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from meridian.application.development.earlierlinks import Link
from meridian.application.development.earlierrules import sha_of, shown
from meridian.application.development.ports import EARLIER_TEST, NewFinding


@dataclass(frozen=True)
class Failing:
    link: Link  # with the place of the test that ran
    output: str  # the end of its output, clean
    answer: str | None  # of the owner, who kept the scenario
    named: bool = False  # the judge gave the command, and not the earlier run


def _of(results: Sequence[Mapping[str, Any]], link: Link) -> list[Mapping[str, Any]]:
    """Those of `results` of an event that are about the text that `link` has now."""
    key = str(link.document_id), link.scenario, link.text_sha
    return [r for r in results if (r["document_id"], r["scenario"], r["text_sha"]) == key]


def unsettled(results: Sequence[Mapping[str, Any]], link: Link) -> bool:
    """`results`: of the last event."""
    return any(r["result"] not in ("held", "proves") for r in _of(results, link))


def kept(results: Sequence[Mapping[str, Any]], link: Link, answer: str) -> bool:
    """The judge read in this same `answer` that the owner keeps the scenario. Code never reads an
    answer: it can say that the new rule is right. `results`: of all events, oldest first."""
    sha = sha_of(answer)
    read = [r["owner"] for r in _of(results, link) if r.get("owner") and r["answer_sha"] == sha]
    return read[-1:] == ["keep"]


def failing_finding(failing: Failing) -> NewFinding:
    """For the coder. `refused`: the owner kept the scenario, so the coder cannot dispute it. One
    of a `named` test never is: the command of the judge can be wrong."""
    link = failing.link
    detail: dict[str, object] = {
        "document_id": str(link.document_id), "scenario": link.scenario, "result": "fails",
    }  # fmt: skip
    first = f"The change breaks the scenario {link.scenario} of {link.title}."
    now = f"The test {link.name} in {link.path} has this rule, but the product does not pass it:"
    last = "Correct the product."
    if failing.named:
        first = f"The change can break the scenario {link.scenario} of {link.title}."
        now = (
            "Meridian ran the test that the judge named, and it failed. The test is"
            f" {link.name} in {link.path}, and the command is `{link.command}`:"
        )
        last = "Correct the product, or dispute this when the command is wrong."
    if failing.answer is not None:
        first = f"The owner kept the scenario {link.scenario} of {link.title}."
        last = f"The owner answered: {failing.answer}\n{last}"
        if not failing.named:
            detail["refused"] = True
    text = f"{first} It says:\n{shown(link)}\n{now}\n{failing.output}\n{last}"
    return NewFinding(EARLIER_TEST, "important", text, path=link.path, detail=detail)
