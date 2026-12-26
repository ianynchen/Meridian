"""A new text of a prompt, written from the faults of the last reviews (MERIDIAN-259): one agent
session, and the check in code of what it wrote."""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from uuid import uuid4

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import AgentEngine, AgentSession
from meridian.application.assistants.prompts import (
    improve_prompt,
    improve_system,
    session_prompts,
    ste_system,
)
from meridian.application.authoring.content import CONTROL_CHARS
from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.replay import ReplayFailed, failure_of
from meridian.application.improvement.score import Fault

logger = logging.getLogger(__name__)

VERB = "improve"

_ID = re.compile(r'"id": "([^"]+)"')


class ProposalFailed(Exception):
    """The agent gave no text that passes the checks, also after one repair: a lost try. The
    message has the problems of the last answer. `cost_usd` as in `Proposal`."""

    def __init__(self, problems: str, cost_usd: float | None = None) -> None:
        super().__init__(problems)
        self.cost_usd = cost_usd


@dataclass(frozen=True)
class Proposal:
    """The new text of each part, `{file: text}`, and why it is better: one sentence, for the
    owner. `cost_usd`: the session; None when no cost is known."""

    texts: dict[str, str]
    why: str
    cost_usd: float | None = None


def text_problems(
    new: Mapping[str, str], originals: Mapping[str, str], cases: Sequence[ReviewCase]
) -> list[str]:
    """Why the parts `new` cannot be tested, one sentence each; none: they can. `originals`: the
    parts as they ship with Meridian. An id or a title of `cases` that the originals have too is
    not a problem."""
    problems = [f"`{name}` has no text" for name in originals if not new.get(name, "").strip()]
    length, most = _length(new), _most(originals)
    if length > most:
        problems.append(f"all parts together have {length} characters, and {most} are allowed")
    text = "\n\n".join(new.values())
    original = "\n\n".join(originals.values())
    if ids := _named(_ids(cases), text) - _named(_ids(cases), original):
        problems.append(f"it has item ids of a reviewed document: {_listed(ids)}")
    if titles := _named(_titles(cases), text) - _named(_titles(cases), original):
        problems.append(f"it has the title of a reviewed document: {_listed(titles)}")
    # a part is inside a section of the whole prompt, so such a heading takes the text after it
    if headings := re.findall(r"^#{1,2} .*", text, re.MULTILINE):
        problems.append(f"it has a heading above the level ###: {_listed(headings)}")
    return problems


def _length(texts: Mapping[str, str]) -> int:
    return sum(map(len, texts.values()))


def _most(originals: Mapping[str, str]) -> int:
    """The most characters that all parts together can have."""
    return _length(originals) * 5 // 4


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
    Meridian; `cases`: the documents that the texts must not name; `around`: the fixed text of the
    prompt, with a mark at the place of each part; `limits`: those of the settings, by verb;
    `refusals`: why the owner refused earlier texts, the newest first. It keeps no
    state between calls."""

    def __init__(
        self,
        engine: AgentEngine,
        originals: Mapping[str, str],
        cases: Sequence[ReviewCase],
        around: str,
        limits: Mapping[str, Limits] | None = None,
        refusals: Sequence[str] = (),
    ) -> None:
        self._engine = engine
        self._originals = originals
        self._cases = cases
        self._around = around
        self._limits = limits or {}
        self._refusals = refusals

    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        """New texts in place of `texts`, from the `faults` of their reviews (`{case: faults}`).
        One session with at most two turns, the second a repair. Raises `ProposalFailed` when the
        second answer is bad too, and `ReplayFailed` when the engine gives no answer or the time
        limit of the verb ends."""
        seconds = limits_for(self._limits, VERB).time_cap_seconds
        try:
            async with asyncio.timeout(seconds):
                return await self._propose(texts, faults)
        except TimeoutError:  # an engine's own one is a `ReplayFailed`
            raise ReplayFailed(f"the new text took longer than {seconds:g} s") from None

    async def _propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        with session_prompts():
            shown = {case: [asdict(fault) for fault in found] for case, found in faults.items()}
            first = improve_prompt(
                texts,
                self._around,
                shown,
                self._refusals,
                now=_length(texts),
                most=_most(self._originals),
            )
            session = await _of_engine(
                self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system() + "\n\n" + improve_system(),
                    output_schema=_schema([*self._originals]),
                    verb=VERB,
                )
            )
            try:
                return await self._answer(session, first, texts)
            finally:
                try:  # a close error does not lose the answer
                    await session.close()
                except Exception:
                    logger.exception("the %s session did not close", VERB)

    async def _answer(
        self, session: AgentSession, prompt: str, texts: Mapping[str, str]
    ) -> Proposal:
        problems: list[str] = []
        costs: list[float] = []
        for _ in range(2):
            turn = await _of_engine(session.turn(prompt))
            if turn.cost_usd is not None:
                costs.append(turn.cost_usd)
            if not turn.ok or turn.structured_output is None:
                raise ReplayFailed(turn.reason or "no structured output")
            proposal = self._read(turn.structured_output)
            problems = text_problems(proposal.texts, self._originals, self._cases)
            if all(proposal.texts.get(n, "").strip() == t.strip() for n, t in texts.items()):
                problems.append("no part has changed")
            if not proposal.why.strip():
                problems.append("`why` has no text")
            if not problems:
                return replace(proposal, cost_usd=sum(costs) if costs else None)
            told = "\n".join(f"- {problem}" for problem in problems)
            prompt = f"Your answer has these problems:\n{told}\n\nGive the whole answer again."
        raise ProposalFailed("; ".join(problems), sum(costs) if costs else None)

    def _read(self, answer: Mapping[str, object]) -> Proposal:
        """The answer without a part that nobody asked for; a part that is missing stays out.
        Postgres refuses some control characters, so none goes on."""
        parts = answer.get("parts")
        given = parts if isinstance(parts, dict) else {}
        texts = {
            name: CONTROL_CHARS.sub("", str(given[name]))
            for name in self._originals
            if name in given
        }
        return Proposal(texts, CONTROL_CHARS.sub("", str(answer.get("why", ""))))


async def _of_engine[T](work: Awaitable[T]) -> T:
    """`work`; an error of it is a failure of the engine, not a lost try."""
    try:
        return await work
    except Exception as error:  # noqa: BLE001 - each error of the engine ends the improvement
        raise failure_of(error) from None
