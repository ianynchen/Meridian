"""The judge of the changed tests of earlier scenarios (MERIDIAN-294): it asks one agent session
if a test at the head still proves each scenario, and gives typed results. It writes nothing."""

import re
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, Limits
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import (
    earlier_tests_prompt,
    earlier_tests_retry_prompt,
    earlier_tests_system,
)
from meridian.application.assistants.sources import SourceReads
from meridian.application.development.brief import _fenced
from meridian.application.development.earlierlinks import Link
from meridian.application.development.reviewsession import ReviewFailed, ReviewSessions
from meridian.application.development.runs import Runs
from meridian.application.development.schemas import TEXT, list_of, object_of

Result = Literal["proves", "other_rule", "no_test"]
Owner = Literal["keep", "new_rule"]
#: The text of a file at the head; None: the path is no file there.
TextAt = Callable[[str], Awaitable[str | None]]

JUDGE_SCHEMA = object_of(
    results=list_of(
        object_of(
            document_id=TEXT,
            scenario=TEXT,
            result={"enum": ["proves", "other_rule", "no_test"]},
            path=TEXT,
            name=TEXT,
            command=TEXT,
            scenario_quote=TEXT,
            test_quote=TEXT,
            note=TEXT,
            owner={"enum": ["keep", "new_rule", None]},
        )
    )
)


@dataclass(frozen=True)
class Asked:
    link: Link
    old_text: str | None  # the test file at the base
    new_text: str | None  # at the head
    output: str  # `OldTest.output`
    reasons: Sequence[str]  # the coder's `why` for that path
    answer: str | None  # the owner's answer to an earlier question on the same text


@dataclass(frozen=True)
class Judged:
    link: Link
    result: Result
    path: str  # `proves` and `other_rule`: the test at the head; else ""
    name: str
    command: str
    scenario_quote: str  # `other_rule`; else ""
    test_quote: str
    note: str
    owner: Owner | None  # for each result, only with `Asked.answer`


_Key = tuple[str, str]  # the ids of the document and the scenario


def _key(link: Link) -> _Key:
    return str(link.document_id), link.scenario


def _scenario_text(a: Asked) -> str:
    link = a.link
    test = (
        f"document_id: {link.document_id}\nscenario: {link.scenario}\ndocument: {link.title}\n"
        f"test file: {link.path}\ntest: {link.name}\ncommand: {link.command}"
    )
    parts = [
        ("The scenario and its old test", test),
        ("The text in force", link.text),
        ("The result of the old test on the new code", a.output),
        *([("The answer of the owner", a.answer)] if a.answer is not None else []),
    ]
    return "\n\n".join(f"{title}:\n\n{_fenced(text)}" for title, text in parts)


def _files_text(asked: Sequence[Asked], limit: int) -> str:
    """Each test file once, with its old and its new text. All texts together have at most `limit`
    characters: a short text leaves its share to those after it."""
    files = {a.link.path: a for a in asked}
    left, texts = limit, 2 * len(files)

    def block(text: str | None, where: str) -> str:
        nonlocal left, texts
        kept = (text or "")[: left // texts]
        left, texts = left - len(kept), texts - 1
        if text is None:
            return f"The file is not {where}."
        cut = f"\n\nThis text is cut at {len(kept)} characters." if len(kept) < len(text) else ""
        return _fenced(kept) + cut

    return "\n\n".join(
        f"The path:\n\n{_fenced(path)}\n\n"
        f"The old text:\n\n{block(a.old_text, 'at the base')}\n\n"
        f"The text at the head:\n\n{block(a.new_text, 'at the head')}\n\n"
        "The reason of the coder, a claim:\n\n"
        + (_fenced("\n".join(a.reasons)) if a.reasons else "The coder gave no reason.")
        for path, a in files.items()
    )


def _flat(text: str) -> str:
    return " ".join(text.split())


def _in(quote: str, text: str) -> bool:
    """If `quote` is in `text` and says something: it has a word, or it is a full line."""
    flat = _flat(quote)
    if re.search(r"[^\W_]{3}", flat):
        return flat in _flat(text)
    return bool(flat) and flat in map(_flat, text.splitlines())


async def _judge(
    asked: Asked, given: Sequence[Mapping[str, object]], text_at: TextAt
) -> tuple[Judged | None, list[str]]:
    """The result of one scenario, and what is wrong with it."""
    if len(given) != 1:
        return None, ["more than one result" if given else "no result"]
    raw = given[0]
    result = cast(Result, raw["result"])
    found, other = result != "no_test", result == "other_rule"
    judged = Judged(
        asked.link,
        result,
        path=str(raw["path"]) if found else "",
        name=str(raw["name"]) if found else "",
        command=str(raw["command"]) if found else "",
        scenario_quote=str(raw["scenario_quote"]) if other else "",
        test_quote=str(raw["test_quote"]) if other else "",
        note=str(raw["note"]),
        owner=cast("Owner | None", raw["owner"]) if asked.answer is not None else None,
    )
    problems = []
    if asked.answer is not None and judged.owner is None:
        problems.append("`owner` is missing: the owner gave an answer")
    if not found:
        return judged, problems
    problems += [f"`{k}` is empty" for k in ("name", "command") if not str(raw[k]).strip()]
    text = await text_at(judged.path)
    if text is None:
        problems.append("`path` is not a file at the head")
    if other:
        if not _in(judged.scenario_quote, asked.link.text):
            problems.append("`scenario_quote` is not in the text in force, or is too short")
        if text is not None and not _in(judged.test_quote, text):
            problems.append("`test_quote` is not in the file `path` at the head, or is too short")
    return judged, problems


class EarlierJudge:
    def __init__(
        self,
        engine: AgentEngine,
        profile: str,
        reads: SourceReads,
        *,
        brief: str,
        instructions: str,
        limits: Limits,
        runs: Callable[[], Runs],
    ) -> None:
        """As `Reviewer`: `runs` makes the runs of one session."""
        self._sessions = ReviewSessions(engine, profile, reads, limits)
        self._brief, self._instructions, self._runs = brief, instructions, runs
        self._prompt_chars = limits.prompt_chars or DEFAULT_PROMPT_CHARS

    async def ask(self, asked: Sequence[Asked], package: str, text_at: TextAt) -> list[Judged]:
        """One result for each of `asked`, in its order, from one session; what is wrong in the
        first answer is asked for once more. Raises `ReviewFailed` when it is still wrong."""
        if not asked:
            return []
        by_key = {_key(a.link): a for a in asked}
        judged: dict[_Key, Judged] = {}

        async def take(out: dict[str, object]) -> dict[_Key, str]:
            """Keeps the good results of the scenarios that have none, and gives the problems of
            the others."""
            given = defaultdict[_Key, list[Mapping[str, object]]](list)
            for raw in cast(list[dict[str, object]], out["results"]):
                given[str(raw["document_id"]), str(raw["scenario"])].append(raw)
            wrong: dict[_Key, str] = {}
            for key, a in by_key.items():
                if key in judged:
                    continue
                one, problems = await _judge(a, given[key], text_at)
                if one is None or problems:
                    wrong[key] = "; ".join(problems)
                else:
                    judged[key] = one
            return wrong

        async with self._sessions.open(
            "earlier tests", earlier_tests_system, JUDGE_SCHEMA, self._runs()
        ) as session:
            try:
                out = await session.ask(
                    earlier_tests_prompt(
                        self._sessions.sources,
                        _fenced(self._brief),
                        _fenced(self._instructions),
                        "\n\n".join(
                            f"## Scenario {n}\n\n{_scenario_text(a)}"
                            for n, a in enumerate(asked, 1)
                        ),
                        _files_text(asked, self._prompt_chars),
                        _fenced(package),
                    )
                )
            except ReviewFailed as error:
                raise _no_answer(str(error)) from error
            if wrong := await take(out):
                lines = "\n".join(f"- {d} {s}: {why}" for (d, s), why in wrong.items())
                again = await session.ask_once(earlier_tests_retry_prompt(lines))
                if again is not None:
                    wrong = await take(again)
        if wrong:
            raise _no_answer(
                " | ".join(
                    f'{key[1]} of "{by_key[key].link.title}": {why}' for key, why in wrong.items()
                )
            )
        return [judged[_key(a.link)] for a in asked]


def _no_answer(why: str) -> ReviewFailed:
    return ReviewFailed(f"the check of the earlier tests gave no answer: {why}")
