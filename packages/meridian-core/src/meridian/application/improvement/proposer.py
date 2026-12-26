"""A new text of a prompt, written from the faults of the last reviews (MERIDIAN-259): one agent
session, and the check in code of what it wrote."""

import json
import logging
import re
from collections.abc import Awaitable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from uuid import uuid4

from meridian.application.assistants.engine import AgentEngine, AgentSession
from meridian.application.assistants.prompts import (
    improve_prompt,
    improve_system,
    session_prompts,
    ste_system,
)
from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.replay import ReplayFailed, failure_of
from meridian.application.improvement.score import Fault

logger = logging.getLogger(__name__)

VERB = "improve"

_ID = re.compile(r'"id": "([^"]+)"')
#: The list below a line such as "The classes:", and the name that starts each entry.
_LIST = r"^(?:#.*\b{word}\b.*|.*\b{word}\b.*:)\n((?:(?:[-*] |[ \t]+\S).*\n|\n)+)"
_ENTRY = re.compile(r"^[-*] [`*]*([\w-]+)[`*]*:", re.MULTILINE)
_CLASSED = re.compile(r"\bclass\s+`([\w-]+)`|\bof class\s+([\w-]+)")
_RATED = re.compile(
    r"\b(?:rated|rate\s+(?:it|them|(?:the|this|each|such a)\s+finding))\s+(?:as\s+)?"
    r"(?:`([\w-]+)`|(?!(?:only|again|first|last|too)\b)([a-z-]+)"
    r"(?=[.,;:)]|\s+(?:when|if|unless|only|and|or)\b|\s*$))",
    re.IGNORECASE,
)


class ProposalFailed(Exception):
    """The agent gave no text that passes the checks, also after one repair: a lost try. The
    message has the problems of the last answer."""


@dataclass(frozen=True)
class Proposal:
    """The new text of each part, `{file: text}`, and why it is better: one sentence, for the
    owner."""

    texts: dict[str, str]
    why: str


def text_problems(
    new: Mapping[str, str], originals: Mapping[str, str], cases: Sequence[ReviewCase]
) -> list[str]:
    """Why the parts `new` cannot be tested, one sentence each; none: they can. `originals`: the
    parts as they ship with Meridian. An id or a title of `cases` that the originals have too is
    not a problem."""
    problems = [f"`{name}` has no text" for name in originals if not new.get(name, "").strip()]
    length, most = sum(map(len, new.values())), _most(originals)
    if length > most:
        problems.append(f"all parts together have {length} characters, and {most} are allowed")
    text = "\n\n".join(new.values()) + "\n"
    original = "\n\n".join(originals.values())
    if ids := _named(_ids(cases), text) - _named(_ids(cases), original):
        problems.append(f"it has item ids of a reviewed document: {_listed(ids)}")
    if titles := _named(_titles(cases), text) - _named(_titles(cases), original):
        problems.append(f"it has the title of a reviewed document: {_listed(titles)}")
    declaration = load_declaration()
    for word, used, known in (
        ("classes", _CLASSED, declaration.finding_classes),
        ("ratings", _RATED, [rating.id for rating in declaration.ratings]),
    ):
        if unknown := _names_used(text, word, used) - {*known}:
            problems.append(f"it uses {_listed(unknown)}, but the only {word} are {_listed(known)}")
    # a part is inside a section of the whole prompt, so such a heading takes the text after it
    if headings := re.findall(r"^#{1,2} .*", text, re.MULTILINE):
        problems.append(f"it has a heading above the level ###: {_listed(headings)}")
    return problems


def _most(originals: Mapping[str, str]) -> int:
    """The most characters that all parts together can have."""
    return sum(map(len, originals.values())) * 5 // 4


def _ids(cases: Sequence[ReviewCase]) -> set[str]:
    contents = [document.content for case in cases for document in case.documents]
    return set(_ID.findall(json.dumps(contents)))


def _titles(cases: Sequence[ReviewCase]) -> set[str]:
    """The names of the cases too: they are all that the agent sees of a document."""
    return {name for case in cases for name in (case.name, *(d.title for d in case.documents))}


def _named(names: Iterable[str], text: str) -> set[str]:
    """Which of `names` are in `text` as whole words, in any case and with any space."""
    return {
        name
        for name in names
        if re.search(
            rf"(?<![\w-]){r'\s+'.join(map(re.escape, name.split()))}(?!\w)", text, re.IGNORECASE
        )
    }


def _names_used(text: str, word: str, used: re.Pattern[str]) -> set[str]:
    """The names in each list of `word`, and those that `used` finds in a sentence."""
    lists = re.findall(_LIST.format(word=word), text, re.IGNORECASE | re.MULTILINE)
    listed = {name for entries in lists for name in _ENTRY.findall(entries)}
    return listed | {quoted or plain for quoted, plain in used.findall(text)}


def _listed(names: Iterable[str]) -> str:
    return ", ".join(f"`{name}`" for name in sorted(names))


def _schema(names: Iterable[str]) -> dict[str, object]:
    """The reason comes before the texts, as in the appraisal."""
    text = {"type": "string", "minLength": 1}
    parts = {
        "type": "object",
        "additionalProperties": False,
        "properties": {name: text for name in names},
        "required": [*names],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"why": text, "parts": parts},
        "required": ["why", "parts"],
    }


class PromptProposer:
    """Writes new texts for the parts of a prompt. `originals`: the parts as they ship with
    Meridian; `cases`: the documents that the texts must not name. It keeps no state between
    calls, and has no time limit of its own."""

    def __init__(
        self, engine: AgentEngine, originals: Mapping[str, str], cases: Sequence[ReviewCase]
    ) -> None:
        self._engine = engine
        self._originals = originals
        self._cases = cases

    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        """New texts in place of `texts`, from the `faults` of their reviews (`{case: faults}`).
        One session with at most two turns, the second a repair. Raises `ProposalFailed` when the
        second answer is bad too, and `ReplayFailed` when the engine gives no answer."""
        with session_prompts():
            shown = {case: [asdict(fault) for fault in found] for case, found in faults.items()}
            first = improve_prompt(texts, shown, _most(self._originals))
            session = await _of_engine(
                self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system() + "\n\n" + improve_system(),
                    output_schema=_schema([*self._originals]),
                    verb=VERB,
                )
            )
            try:
                return await self._answer(session, first)
            finally:
                try:  # a close error does not lose the answer
                    await session.close()
                except Exception:
                    logger.exception("the %s session did not close", VERB)

    async def _answer(self, session: AgentSession, prompt: str) -> Proposal:
        problems: list[str] = []
        for _ in range(2):
            turn = await _of_engine(session.turn(prompt))
            if not turn.ok or turn.structured_output is None:
                raise ReplayFailed(turn.reason or "no structured output")
            proposal = self._read(turn.structured_output)
            problems = text_problems(proposal.texts, self._originals, self._cases)
            if not proposal.why.strip():
                problems.append("`why` has no text")
            if not problems:
                return proposal
            told = "\n".join(f"- {problem}" for problem in problems)
            prompt = f"Your answer has these problems:\n{told}\n\nGive the whole answer again."
        raise ProposalFailed("; ".join(problems))

    def _read(self, answer: Mapping[str, object]) -> Proposal:
        """The answer without a part that nobody asked for; a part that is missing stays out."""
        parts = answer.get("parts")
        given = parts if isinstance(parts, dict) else {}
        texts = {name: str(given[name]) for name in self._originals if name in given}
        return Proposal(texts, str(answer.get("why", "")))


async def _of_engine[T](work: Awaitable[T]) -> T:
    """`work`; an error of it is a failure of the engine, not a lost try."""
    try:
        return await work
    except Exception as error:  # noqa: BLE001 - each error of the engine ends the improvement
        raise failure_of(error) from None
