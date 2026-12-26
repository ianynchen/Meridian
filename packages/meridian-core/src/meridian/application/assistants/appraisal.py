"""The appraisal (MERIDIAN-256): after a round, an agent says what each item that an agent raised
was worth, what the review as a whole did not ask, and which problems it missed.

`Selection` (`appraisal_groups.py`) chooses what to judge, `_problems` checks an answer, `_rows`
makes the results, and `Appraiser` runs the sessions and saves. An appraisal takes no run lock and never raises."""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple
from uuid import UUID, uuid4

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.appraisal_groups import Group, RaisedItem, Selection
from meridian.application.assistants.budget import fit
from meridian.application.assistants.engine import AgentEngine, AgentSession
from meridian.application.assistants.passes import _closed
from meridian.application.assistants.prompts import (
    _json,
    appraise_missed_system,
    appraise_prompt,
    appraise_repair_prompt,
    appraise_system,
    session_prompts,
    ste_system,
)
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.render import folded
from meridian.application.authoring.service import quoted
from meridian.application.docmodel import review_criteria_part
from meridian.application.docmodel.evidence import without_markers
from meridian.application.ports import (
    APPRAISAL_FORMS,
    APPRAISAL_MISSED,
    APPRAISAL_NEEDS,
    AppraisalRow,
    AppraisalStore,
)
from meridian.domain.docmodel import Declaration, Normalization

__all__ = ["Appraiser", "Group", "RaisedItem"]

logger = logging.getLogger(__name__)

VERB = "appraise"


# -- the prompt --------------------------------------------------------------


def _chain(declaration: Declaration) -> str:
    """Each document type, the top one first: its id, title, what it owns and who is next."""
    return "\n".join(
        f"- `{t.id}` ({t.title}) owns: {t.owns}. Belongs: {'; '.join(t.lane.belongs)}."
        f" Next: {t.next_writer}."
        for t in declaration.document_types
    )


def _shown(n: int, item: RaisedItem) -> dict[str, object]:
    """One item as data for the prompt, with no name of a person and no session id."""
    note, *replies = item.messages
    return {
        "n": n,
        "class": item.thread.class_,
        "raised_on": item.raised_on,
        "block": item.thread.block_id,
        "note": without_markers(note.body),
        "replies": [
            {"author": m.author.partition(":")[0], "body": without_markers(m.body)} for m in replies
        ],
        "state": item.thread.state,
        "state_reason": item.thread.state_reason,
    }


def _shown_earlier(old: RaisedItem, items: Sequence[RaisedItem]) -> dict[str, object]:
    """An earlier item as data for the prompt. `before`: the first of `items` that came after it."""
    at = old.thread.created_at
    return {
        "before": next((n for n, i in enumerate(items, 1) if i.thread.created_at > at), None),
        "class": old.thread.class_,
        "block": old.thread.block_id,
        "note": without_markers(old.messages[0].body),
        "state": old.thread.state,
        "state_reason": old.thread.state_reason,
    }


def _first_prompt(
    declaration: Declaration, group: Group, budget: int | None
) -> tuple[str, list[str], Sequence[RaisedItem]]:
    """The first prompt, with the parents and the earlier items in it. Over `budget` the earlier
    items go, the oldest first, then the parents, the top one first."""
    items = _json([_shown(n, item) for n, item in enumerate(group.items, 1)])

    def prompt(parents: Sequence[str], earlier: Sequence[RaisedItem]) -> str:
        cut = len(group.earlier) - len(earlier)
        note = f"Left out: the {cut} oldest, because the prompt was too long.\n\n" if cut else ""
        return appraise_prompt(
            _chain(declaration), review_criteria_part(declaration, group.doc_type),
            "\n\n".join(parents) or None, group.doc_type, group.text,
            note + _json([_shown_earlier(i, group.items) for i in earlier]), items,
            no_review=group.view == "raised" and group.run_id is None, narrow=not group.full,
        )  # fmt: skip

    heads = [f"# The parent document: {doc_type}\n\n" for doc_type, _ in group.parents]
    parts: list[tuple[str, str | None]] = [
        (head + text, head + "Left out: the prompt was too long.")
        for head, (_, text) in zip(heads, group.parents, strict=True)
    ]
    olds = [(_json([_shown_earlier(i, group.items)]), "") for i in group.earlier]
    texts, _ = fit([*olds, *parts, (prompt([], ()), None)], budget)
    kept = group.earlier[texts[: len(olds)].count("") :]
    parents = texts[len(olds) : -1]
    return prompt(parents, kept), parents, kept


# -- the answer and its checks -----------------------------------------------

_TEXT: dict[str, object] = {"type": "string"}
_NUMBER: dict[str, object] = {"type": "integer"}


def _enum(*values: str) -> dict[str, object]:
    return {"type": "string", "enum": list(values)}


def _list(item: dict[str, object], **more: object) -> dict[str, object]:
    return {"type": "array", "items": item, **more}


def _schema(declaration: Declaration, view: str) -> dict[str, Any]:
    """The output of a session. The reason comes before the answers: a model that gives its
    answer first rarely changes it."""
    document = _enum(*(t.id for t in declaration.document_types))
    answers: dict[str, object] = (
        {"missed": _enum(*APPRAISAL_MISSED)}
        if view == "missed"
        else {
            "need": _enum(*APPRAISAL_NEEDS),
            "document": document,
            "form": _enum(*APPRAISAL_FORMS),
        }
    )
    item = {"n": _NUMBER, "topic": _TEXT, "reason": _TEXT, "quote": _TEXT, **answers,
            "sure": {"type": "boolean"}}  # fmt: skip
    if view == "missed":
        return _closed({"items": _list(_closed(item))})
    asked: dict[str, object] = {
        "question": _TEXT,
        "why": _TEXT,
        "quote": _TEXT,
        "items": _list(_NUMBER),
    }
    later: dict[str, object] = {"quote": _TEXT, "document": document, "why": _TEXT}
    return _closed(
        {
            "items": _list(_closed(item)),
            "not_asked": _list(_closed(asked), maxItems=3),
            "later_text": _list(_closed(later), maxItems=3),
        }
    )


def _quotable(
    group: Group, parents: Sequence[str], earlier: Sequence[RaisedItem], rules: Normalization
) -> list[str]:
    """The texts that the agent got, paragraph by paragraph: normalized, and as they are (the
    normalizer refuses a long one, and can pair the marks of two fields of one item)."""
    texts = [p for text in (group.text, *parents) for p in text.split("\n\n")]
    for item in group.items:
        texts += [str(without_markers(m.body)) for m in item.messages]
        texts.append(item.thread.state_reason or "")
    for item in earlier:
        texts += [str(without_markers(item.messages[0].body)), item.thread.state_reason or ""]
    return [form for t in texts for form in (folded(t, rules), " ".join(t.split()))]


type _Answer = Mapping[str, Sequence[Mapping[str, Any]]]


class _Problem(NamedTuple):
    """`words`: those of the answer that it is about, for the agent only. They can be text of the
    document, so an error, which goes to the log, has only `what`."""

    what: str
    words: str = ""

    def for_agent(self) -> str:
        return f"{self.what}: {self.words!r}" if self.words else self.what


def _problems(
    answer: _Answer, group: Group, schema: Mapping[str, Any], texts: Sequence[str],
    rules: Normalization,
) -> list[_Problem]:  # fmt: skip
    """What is wrong with an answer, one sentence each; none: it passes."""
    numbers = range(1, len(group.items) + 1)
    problems: list[_Problem] = []
    try:
        count = Counter(e["n"] for e in answer["items"])
        problems += [_Problem(f"item {n} has no answer") for n in numbers if not count[n]]
        problems += [_Problem(f"item {n} has {c} answers") for n, c in count.items() if c > 1]
        named = [*count]
        # the lists of the round are not saved for a narrow review or for no review
        for part in schema["properties"] if group.as_a_whole else ("items",):
            fields = schema["properties"][part]["items"]["properties"]
            for n, entry in enumerate(answer[part], 1):
                where = f"item {entry['n']}" if part == "items" else f"{part} {n}"
                values = {field: entry[field] for field in fields}  # each one must be there
                problems += [
                    _Problem(f"{where}: this is not a value of `{field}`", str(values[field]))
                    for field, spec in fields.items()
                    if "enum" in spec and values[field] not in spec["enum"]
                ]
                quote = str(values["quote"])
                if quote.strip():
                    if not quoted(quote, texts, rules):
                        what = f"{where}: the quote is in no text (copy the exact words of a text)"
                        problems.append(_Problem(what, quote))
                elif part != "items":
                    problems.append(_Problem(f"{where} needs a quote"))
                named += values.get("items", ())
        problems += [
            _Problem(f"there is no item {n}") for n in dict.fromkeys(named) if n not in numbers
        ]
    except (KeyError, TypeError):
        return [_Problem("the answer is malformed: give it as the schema says, with each field")]
    return problems


def _rows(group: Group, session_id: str, answer: _Answer) -> list[AppraisalRow]:
    """The results of one group: a row for each item; of a review also one for the round, and of a
    full one also one for each entry of the two lists."""
    now = datetime.now(UTC)
    rows: list[AppraisalRow] = []

    def add(view: Any, topic: str = "", reason: str = "", quote: str = "", **over: Any) -> None:
        empty = {"thread_id": None, "need": None, "document": None, "form": None, "missed": None,
                 "threads": (), "sure": True}  # fmt: skip
        rows.append(
            AppraisalRow(
                id=uuid4(), document_id=group.document_id, view=view, run_id=group.run_id,
                session_id=session_id, topic=topic, reason=reason, quote=quote,
                # one step apart: the store gives them back in the order of the answer
                created_at=now + timedelta(microseconds=len(rows)), **{**empty, **over},
            )
        )  # fmt: skip

    for e in sorted(answer["items"], key=lambda e: int(e["n"])):
        answers = {k: e[k] for k in ("need", "document", "form", "missed", "sure") if k in e}
        thread_id = group.items[e["n"] - 1].thread.id
        add(group.view, e["topic"], e["reason"], e["quote"], thread_id=thread_id, **answers)
    if group.view == "raised" and group.run_id is not None:
        add("round")
    if group.as_a_whole:
        for e in answer["not_asked"]:
            threads = tuple(group.items[n - 1].thread.id for n in e["items"])
            add("not-asked", e["question"], e["why"], e["quote"], threads=threads)
        for e in answer["later_text"]:
            add("later-text", "", e["why"], e["quote"], document=e["document"])
    return rows


# -- the sessions ------------------------------------------------------------


class Appraiser:
    """Judges what the agents raised on a document. It keeps no state between calls, so two
    appraisals can run at the same time: the store keeps the first result of each item.

    Call it outside a run: a session inside one would count as a session of that run."""

    def __init__(
        self,
        service: AuthoringService,
        store: AppraisalStore,
        engine: AgentEngine,
        declaration: Declaration,
        settings: RunnerSettings,
        on_judged: Callable[[Group, Sequence[AppraisalRow]], Awaitable[None]] | None = None,
    ) -> None:
        """`on_judged` gets each full review that `appraise` judged, with its saved results."""
        self._service = service
        self._store = store
        self._engine = engine
        self._declaration = declaration
        self._settings = settings
        self._on_judged = on_judged

    async def ratified_documents(self) -> list[UUID]:
        """The ratified documents: a start of Meridian takes what a failure after Ratify left."""
        return await self._store.ratified_documents()

    async def groups(self, document_id: UUID) -> list[Group]:
        """What has no result yet. Raises `DocumentNotFound`."""
        document = await self._service.document(document_id)
        return await Selection(self._service, self._store, self._declaration, document).groups()

    async def judge(self, group: Group) -> list[AppraisalRow]:
        """The results of `group`, not saved. Raises when the agent fails: the engine, the time
        limit of the verb, or a second answer that does not pass the checks."""
        session_id = str(uuid4())
        with session_prompts():
            return _rows(group, session_id, await self._answer(group, session_id))

    async def appraise(self, document_id: UUID) -> None:
        """Judge and save each group. It never raises: what fails has no result, so the next
        appraisal takes it again."""
        try:
            groups = await self.groups(document_id)
        except Exception:
            logger.exception("document %s: the items to appraise were not read", document_id)
            return
        for group in groups:
            try:
                rows = await self.judge(group)
                await self._store.add_appraisals(rows)
            except Exception:
                logger.exception("document %s: a group was not appraised", document_id)
                continue
            if self._on_judged is None or not group.as_a_whole:
                continue
            try:
                await self._on_judged(group, rows)
            except Exception:  # the results are saved
                logger.exception("document %s: a judged review was not passed on", document_id)

    async def _answer(self, group: Group, session_id: str) -> _Answer:
        """At most two turns, the second a repair."""
        system = appraise_missed_system() if group.view == "missed" else appraise_system()
        schema = _schema(self._declaration, group.view)
        first, parents, earlier = _first_prompt(
            self._declaration, group, self._settings.prompt_chars
        )
        rules = self._declaration.normalization
        texts = _quotable(group, parents, earlier, rules)
        seconds = limits_for(self._settings.limits, VERB).time_cap_seconds
        cap = asyncio.timeout(seconds)
        session: AgentSession | None = None
        try:
            async with cap:
                session = await self._engine.open_session(
                    session_id=session_id,
                    system_prompt=ste_system() + "\n\n" + system,
                    output_schema=schema,
                    verb=VERB,
                )
                prompt = first
                for _ in range(2):
                    turn = await session.turn(prompt)
                    answer: Any = turn.structured_output
                    if not turn.ok or answer is None:
                        problem = turn.reason or "no structured output"
                        if turn.session_lost:  # a second turn cannot work in a lost session
                            break
                        prompt = appraise_repair_prompt(f"- {problem}") + "\n\n" + first
                        continue
                    if not (problems := _problems(answer, group, schema, texts, rules)):
                        return answer  # type: ignore[no-any-return]
                    problem = "; ".join(p.what for p in problems[:3])
                    prompt = appraise_repair_prompt(
                        "\n".join(f"- {p.for_agent()}" for p in problems)
                    )
                raise ValueError(problem)
        except TimeoutError as error:
            if not cap.expired():  # the engine's own timeout
                raise
            raise ValueError(f"the appraisal took longer than {seconds:g} s") from error
        finally:
            if session is not None:
                try:  # a close error does not lose the answer
                    await session.close()
                except Exception:
                    logger.exception("the %s session did not close", VERB)
