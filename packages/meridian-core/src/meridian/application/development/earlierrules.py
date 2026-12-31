"""What follows from the result of each earlier scenario (MERIDIAN-294): the findings, the question
to the owner, and the entry of the event that a later check reads. Pure: no store, no clone."""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from meridian.application.development.earlierjudge import Judged, Result
from meridian.application.development.earlierlinks import Link
from meridian.application.development.ports import EARLIER_TEST, NewFinding


@dataclass(frozen=True)
class Case:
    """A scenario that the judge got: its result, the reason of the coder ("": none), and the
    answer of the owner to an earlier question about the same text."""

    judged: Judged
    reason: str
    answer: str | None


@dataclass(frozen=True)
class EarlierQuestion:
    document_id: UUID  # holds the scenarios
    scenarios: tuple[str, ...]
    text_shas: tuple[str, ...]
    question: str


def shown(link: Link) -> str:
    """The scenario for a person: its name and its own words. `Link.text` also has the ids and the
    references, for the judge."""
    words = [
        f"{key.capitalize()}: {_sentence(link.item[key])}"
        for key in ("given", "input", "steps", "expected")
        if link.item.get(key)
    ]
    name = link.item.get("name")
    return "\n".join([_sentence(name), *words] if name else words)


def _sentence(value: object) -> str:
    """With its end: a question to the owner is one line."""
    text = str(value).rstrip()
    return text if text.endswith((".", "!", "?", ":")) else f"{text}."


def _for_owner(case: Case) -> bool:
    """The answer goes before the result: no agent undoes a rule that the owner called right."""
    judged = case.judged
    return judged.owner == "new_rule" or judged.result == "other_rule" and judged.owner is None


def findings_of(cases: Sequence[Case]) -> list[NewFinding]:
    """For the coder. `refused`: the owner kept the scenario, so the coder cannot dispute it."""
    found = []
    for case in cases:
        judged, link = case.judged, case.judged.link
        if judged.result == "proves" or _for_owner(case):
            continue
        if judged.result == "no_test":
            now = f"No test at the head proves it. The old test: {link.name} in {link.path}."
        else:
            now = (
                f'The test {judged.name} in {judged.path} has another rule: "{judged.test_quote}".'
            )
        detail: dict[str, object] = {
            "document_id": str(link.document_id), "scenario": link.scenario,
            "result": judged.result,
        }  # fmt: skip
        if judged.owner == "keep":
            first = f"The owner kept the scenario {link.scenario} of {link.title}."
            last = (
                f"The owner answered: {case.answer}\nPut the rule back in the code and in the test."
            )
            detail["refused"] = True
        else:
            first = f"The change removed the test of {link.scenario} of {link.title}."
            last = "Add a test that proves the scenario."
        text = f"{first} It says:\n{shown(link)}\n{now} {judged.note}\n{last}"
        path = judged.path or link.path
        found.append(NewFinding(EARLIER_TEST, "important", text, path=path, detail=detail))
    return found


def waiting_of(cases: Sequence[Case]) -> list[NewFinding]:
    """For the owner, when the run does not stop on a question: `detail.waits`."""
    merge = 'Then press "Merge" on this work order.'
    found = []
    for case in filter(_for_owner, cases):
        judged, link = case.judged, case.judged.link
        if judged.result == "no_test":
            now = f"No test at the head proves it. The old test: {link.name} in {link.path}."
        else:
            quote = f' has: "{judged.test_quote}"' if judged.test_quote else " proves it"
            now = f"The test {judged.name} in {judged.path}{quote}."
        if judged.owner == "new_rule":
            last = (
                f"The owner answered: {case.answer}\nThe new rule is right, but the document has the"
                f" old one. Correct {link.scenario} in {link.title} and ratify it. {merge}"
            )
        else:
            last = (
                'To keep the scenario, press "Add a note" on this work order and write which rule to'
                f" put back. To accept the new rule, correct {link.scenario} in {link.title} and"
                f" ratify it. {merge}"
            )
        text = (
            f"The change has another rule than {link.scenario} of {link.title}. It says:\n"
            f"{shown(link)}\n{now} {judged.note}\n{last}"
        )
        detail = {
            "document_id": str(link.document_id), "scenario": link.scenario,
            "result": judged.result, "waits": True,
        }  # fmt: skip
        path = judged.path or link.path
        found.append(NewFinding(EARLIER_TEST, "important", text, path=path, detail=detail))
    return found


def question_of(cases: Sequence[Case]) -> EarlierQuestion | None:
    """One question about one document: the first one that needs the owner."""
    waiting = [c for c in cases if _for_owner(c)]
    if not waiting:
        return None
    document_id = waiting[0].judged.link.document_id
    waiting = [c for c in waiting if c.judged.link.document_id == document_id]
    parts = [_correct(c) for c in waiting if c.judged.owner == "new_rule"]
    if new := [_which(c) for c in waiting if c.judged.owner is None]:
        parts += ["Which one is right, the scenario or the new test?", *new]
    links = [c.judged.link for c in waiting]
    return EarlierQuestion(
        document_id, tuple(k.scenario for k in links), tuple(k.text_sha for k in links),
        " ".join(parts),
    )  # fmt: skip


def _which(case: Case) -> str:
    judged = case.judged
    reason = f'says: "{case.reason}"' if case.reason else "gave no reason."
    return (
        f'{judged.link.scenario} says: "{shown(judged.link)}" The test `{judged.name}` now has:'
        f' "{judged.test_quote}". {judged.note} The coding agent {reason}'
    )


def _correct(case: Case) -> str:
    link = case.judged.link
    return (
        f"You said that the new rule is right. {link.title} still says:"
        f' "{shown(link)}" Correct {link.scenario} there, ratify it,'
        " and press Start again."
    )


def sha_of(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()[:12]


def result_entry(
    link: Link, result: str, files: Mapping[str, str | None], case: Case | None = None
) -> dict[str, object]:
    """One of `results` of the event. `files`: the blob ids at the head of the old test file and of
    the one that the judge named. `case`: None when the judge did not get the scenario. The entry
    keeps the result of the judge when `result` is another one. The place is not cleaned: a later
    run runs the command."""
    judged = case.judged if case else None
    place = judged or link
    entry: dict[str, object] = {
        "document_id": str(link.document_id), "scenario": link.scenario, "result": result,
        "path": place.path, "name": place.name, "command": place.command,
        "text_sha": link.text_sha, "files": dict(files),
        "answer_sha": sha_of(case.answer) if case else None, "note": judged.note if judged else "",
    }  # fmt: skip
    if judged:
        entry |= {
            "scenario_quote": judged.scenario_quote, "test_quote": judged.test_quote,
            "owner": judged.owner, "judged": judged.result,
        }  # fmt: skip
    return entry


def judged_again(
    entry: Mapping[str, Any], link: Link, files: Mapping[str, str | None], answer: str | None,
    *, same_head: bool,
) -> Judged | None:  # fmt: skip
    """The answer of the judge in `entry`, while the text, the files and the answer of the owner are
    the same. `no_test` holds only at the same head: a file with another name can have the test
    now."""
    result = entry.get("judged", entry["result"])
    if result in ("held", "fails") or result == "no_test" and not same_head:
        return None
    if (entry["text_sha"], entry["files"], entry["answer_sha"]) != (
        link.text_sha, dict(files), sha_of(answer),
    ):  # fmt: skip
        return None
    return Judged(
        link, cast(Result, result), entry["path"], entry["name"], entry["command"],
        entry["scenario_quote"], entry["test_quote"], entry["note"], entry["owner"],
    )  # fmt: skip
