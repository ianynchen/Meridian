"""The review quality (MERIDIAN-256): the results of the appraiser of one document type, counted,
and the owner's corrections of them. The appraiser writes the results; this module never judges."""

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from binnacle_core import Actor

from meridian.application.docmodel import load_declaration
from meridian.application.ports import (
    APPRAISAL_FORMS,
    APPRAISAL_MISSED,
    APPRAISAL_NEEDS,
    AgentSessionRow,
    AppraisalRow,
    AppraisalStore,
    DocumentStore,
)

#: Whether the check of the appraiser with the 25 agreed answers passed (the design, "Verify the
#: appraisal, one time").
VERIFIED = False

#: With fewer items than this, a prompt has counts and no percentage.
MIN_ITEMS = 20

#: The files of the review prompt, by the titles that a session records.
REVIEW_PROMPT = frozenset({"review-system", "review-find", "review-worth", "review-write"})

type _Answers = Mapping[str, str]


class BadCorrection(ValueError):
    """A correction with a value that does not exist, or with the answers of another view."""


@dataclass(frozen=True)
class Correction:
    """The owner's answer: `right` (the agent's answers are correct), or the answers of the view."""

    right: bool = False
    need: str | None = None
    document: str | None = None
    form: str | None = None
    missed: str | None = None


@dataclass(frozen=True)
class Counts:
    """Each item is in one count. `items` is the sum of the counts without `not_decided`."""

    items: int
    useful: int  # something is needed, and it was raised in a good way
    wrong_document: int
    bad_question: int  # the three other forms
    nothing: int  # nothing was needed
    not_decided: int


@dataclass(frozen=True)
class RoundCounts:
    """`Drafting`, or `Review N`: the N-th succeeded review of each document, added up."""

    name: str
    counts: Counts
    missed: int | None  # problems that this review could have seen; None: Drafting


@dataclass(frozen=True)
class PromptCounts:
    """The items that the sessions with one system prompt, declaration and model raised."""

    verb: str | None
    prompt: str | None  # the title of the system prompt; None: the session has no prompt
    version: int | None  # of the review prompt: the highest one of its files
    hash: str | None  # of all its files
    declaration: int | None
    model: str
    counts: Counts
    useful_percent: int | None  # of `items`; None: fewer than `MIN_ITEMS`


@dataclass(frozen=True)
class FormCount:
    form: str
    count: int


@dataclass(frozen=True)
class Result:
    """One result, with the agent's answers and the owner's correction beside them."""

    row: AppraisalRow  # `row.document_id` is the document whose review or draft is judged
    title: str  # of that document
    note: str | None  # the item's first message; None: a result of the round as a whole
    thread_document_id: UUID | None  # the document that holds the item: it can be a parent


@dataclass(frozen=True)
class Agreement:
    corrections: int  # the item results that the owner answered
    same: int  # those where the owner's answer is the agent's


@dataclass(frozen=True)
class QualityReport:
    """A correction counts in place of the agent's answer. Each list of results is newest first."""

    rows: tuple[RoundCounts, ...]
    prompts: tuple[PromptCounts, ...]  # the prompt of the newest item first
    most_frequent: FormCount | None  # the most frequent form that is not `good`
    not_asked: tuple[Result, ...]
    later_text: tuple[Result, ...]
    results: tuple[Result, ...]  # the views `raised` and `missed`
    agreement: Agreement
    verified: bool


# -- the answers of a result --------------------------------------------------


def _own(row: AppraisalRow) -> dict[str, str]:
    """The agent's answers."""
    answers = {
        "need": row.need, "document": row.document, "form": row.form, "missed": row.missed,
    }  # fmt: skip
    return {field: value for field, value in answers.items() if value is not None}


def _answers(row: AppraisalRow) -> _Answers:
    """The answers that count: the owner's correction, else the agent's."""
    return _own(row) if row.corrected is None else row.corrected


def _corrected(row: AppraisalRow, answer: Correction) -> dict[str, str]:
    """What to save for `answer` on `row`. Raises `BadCorrection`."""
    fields = {
        "need": answer.need, "document": answer.document, "form": answer.form,
        "missed": answer.missed,
    }  # fmt: skip
    given = {field: value for field, value in fields.items() if value is not None}
    if row.view == "round":
        raise BadCorrection("A round has no answer to correct")
    if answer.right:
        if given:
            raise BadCorrection("Give `right` or the answers, not both")
        return _own(row)
    allowed: Mapping[str, Sequence[str]]
    if row.view == "raised":
        types = [t.id for t in load_declaration().document_types]
        allowed = {"need": APPRAISAL_NEEDS, "document": types, "form": APPRAISAL_FORMS}
    elif row.view == "missed":
        allowed = {"missed": APPRAISAL_MISSED}
    else:
        allowed = {"need": ("nothing",)}
    if given.keys() != allowed.keys():
        names = ", ".join(f"`{field}`" for field in allowed)
        raise BadCorrection(f"A `{row.view}` result takes `right`, or {names}")
    for field, value in given.items():
        if value not in allowed[field]:
            raise BadCorrection(f"{value!r} is not a value of `{field}`")
    return given


# -- the counts ---------------------------------------------------------------


def _bad_form(answers: _Answers) -> str | None:
    """The fault of an item where something is needed; None: it has no fault, or no need."""
    if answers["need"] in ("not-decided", "nothing") or answers["form"] == "good":
        return None
    return answers["form"]


def _count_of(answers: _Answers) -> str:
    """The one count of an item."""
    if answers["need"] == "not-decided":
        return "not_decided"
    if answers["need"] == "nothing":
        return "nothing"
    if (fault := _bad_form(answers)) is None:
        return "useful"
    return "wrong_document" if fault == "wrong-document" else "bad_question"


def fault_of(row: AppraisalRow) -> str | None:
    """The fault of a `raised` result: `nothing` (nothing was needed) or its bad form; None: it is
    useful or not decided."""
    answers = _answers(row)
    return "nothing" if answers["need"] == "nothing" else _bad_form(answers)


def is_bad(answers: Mapping[str, str]) -> bool:
    """Whether a `raised` result with these answers is in `Counts.items` and not in `useful`."""
    return _count_of(answers) not in ("useful", "not_decided")


def count_items(raised: Iterable[AppraisalRow]) -> Counts:
    """The counts of `raised` results."""
    found = Counter(_count_of(_answers(row)) for row in raised)
    return Counts(
        items=found.total() - found["not_decided"],
        useful=found["useful"],
        wrong_document=found["wrong_document"],
        bad_question=found["bad_question"],
        nothing=found["nothing"],
        not_decided=found["not_decided"],
    )


def score_value(counts: Counts, not_asked: int, not_found: int = 0) -> float:
    """The score of a review, from 0 to 1. `not_found`: the known defects that it did not find."""
    whole = counts.useful + counts.items + not_asked + not_found
    return 2 * counts.useful / whole if whole else 1.0


def _rounds(rows: Sequence[AppraisalRow], numbers: Mapping[UUID, int]) -> tuple[RoundCounts, ...]:
    """Drafting, then each review number that has a result. `numbers` has the succeeded reviews;
    a result of another run is in no row."""
    found: dict[int, list[AppraisalRow]] = {}  # 0: drafting
    for row in rows:
        number = 0 if row.run_id is None else numbers.get(row.run_id)
        if number is not None:
            found.setdefault(number, []).append(row)
    return tuple(
        RoundCounts(
            name=f"Review {number}" if number else "Drafting",
            counts=count_items(r for r in own if r.view == "raised"),
            missed=sum(r.view == "missed" and _answers(r)["missed"] == "missed" for r in own)
            if number
            else None,
        )
        for number, own in sorted(found.items())
    )


def _system_prompt(session: AgentSessionRow) -> Mapping[str, object]:
    """`<verb>-system`, else the first title that ends with `-system`, else the first prompt."""
    prompts = session.prompts
    exact = [p for p in prompts if p["title"] == f"{session.verb}-system"]
    system = [p for p in prompts if str(p["title"]).endswith("-system")]
    return next(iter([*exact, *system, *prompts]), {})


def _prompt_files(session: AgentSessionRow) -> Sequence[Mapping[str, object]]:
    """The files of the system prompt: that of a review has more than one."""
    main = _system_prompt(session)
    if main.get("title") == "review-system":
        return [p for p in session.prompts if p["title"] in REVIEW_PROMPT]
    return [main] if main else []


def _version(files: Iterable[Mapping[str, object]]) -> int:
    """A stored version changes only some files; the others keep the version of the file."""
    return max(int(str(p["version"])) for p in files)


def review_version(session: AgentSessionRow) -> int | None:
    """The version of the review prompt that the session had; None when a file or its version (0) is
    not known."""
    files = _prompt_files(session)
    known = {p["title"] for p in files if p["version"]} == REVIEW_PROMPT
    return _version(files) if known else None


def _hash(files: Sequence[Mapping[str, object]]) -> str | None:
    """One hash for all the files; that of the file when there is one."""
    if len(files) < 2:
        return str(files[0]["hash"]) if files else None
    hashes = sorted(f"{p['title']} {p['hash']}" for p in files)
    return hashlib.sha256("\n".join(hashes).encode()).hexdigest()[:12]


def _by_prompt(
    raised: Iterable[tuple[AppraisalRow, AgentSessionRow | None]],
) -> tuple[PromptCounts, ...]:
    """The items by what their session used. An item with no session row is left out."""
    found: dict[tuple[object, ...], tuple[AgentSessionRow, list[AppraisalRow]]] = {}
    for row, session in raised:
        if session is None:
            continue
        key = (session.verb, _system_prompt(session).get("title"), _hash(_prompt_files(session)),
               session.declaration, session.model)  # fmt: skip
        found.setdefault(key, (session, []))[1].append(row)
    return tuple(_prompt_counts(session, count_items(own)) for session, own in found.values())


def _prompt_counts(session: AgentSessionRow, counts: Counts) -> PromptCounts:
    files = _prompt_files(session)
    enough = counts.items >= MIN_ITEMS
    return PromptCounts(
        verb=session.verb,
        prompt=str(_system_prompt(session)["title"]) if files else None,
        version=_version(files) if files else None,
        hash=_hash(files),
        declaration=session.declaration,
        model=session.model,
        counts=counts,
        useful_percent=round(100 * counts.useful / counts.items) if enough else None,
    )


def _most_frequent(raised: Iterable[AppraisalRow]) -> FormCount | None:
    """Of two forms with the same count, the first in the order of `APPRAISAL_FORMS`."""
    found = Counter(_bad_form(_answers(row)) for row in raised)
    form = max(APPRAISAL_FORMS, key=lambda f: found[f])
    return FormCount(form, found[form]) if found[form] else None


def _same(corrected: _Answers, own: _Answers) -> bool:
    """The form says nothing of an item where nothing is needed, so it has no part there."""
    if corrected.get("need") == own.get("need") == "nothing":
        return corrected["document"] == own["document"]
    return corrected == own


def _agreement(judged: Iterable[AppraisalRow]) -> Agreement:
    same = [_same(row.corrected, _own(row)) for row in judged if row.corrected is not None]
    return Agreement(len(same), sum(same))


# -- the service --------------------------------------------------------------


class ReviewQuality:
    """The report of a document type, and the owner's corrections."""

    def __init__(self, documents: DocumentStore, store: AppraisalStore) -> None:
        self._documents = documents
        self._store = store

    async def report(self, doc_type: str) -> QualityReport:
        """The results of all documents of the type, with a fixed number of queries."""
        titles = {
            d.id: d.title for d in await self._documents.list_documents() if d.doc_type == doc_type
        }
        rows = (await self._store.appraisals([*titles]))[::-1]  # newest first
        numbers = await self._review_numbers([*titles])
        thread_ids = list(dict.fromkeys(r.thread_id for r in rows if r.thread_id is not None))
        threads = await self._documents.threads_by_id(thread_ids)
        notes = await self._documents.first_messages(thread_ids)
        sessions = await self._store.sessions_by_id(
            sorted({t.session_id for t in threads.values() if t.session_id is not None})
        )

        def result(row: AppraisalRow) -> Result:
            title = titles[row.document_id]
            if row.thread_id is None:
                return Result(row, title, None, None)
            thread = threads[row.thread_id]
            return Result(row, title, notes[thread.id].body, thread.document_id)

        def session_of(row: AppraisalRow) -> AgentSessionRow | None:
            assert row.thread_id is not None  # a check of the table: the view is `raised`
            return sessions.get(threads[row.thread_id].session_id or "")

        def listed(view: str) -> tuple[Result, ...]:
            return tuple(
                result(r) for r in rows if r.view == view and _answers(r).get("need") != "nothing"
            )

        raised = [r for r in rows if r.view == "raised"]
        judged = [r for r in rows if r.view in ("raised", "missed")]
        return QualityReport(
            rows=_rounds(rows, numbers),
            prompts=_by_prompt((r, session_of(r)) for r in raised),
            most_frequent=_most_frequent(raised),
            not_asked=listed("not-asked"),
            later_text=listed("later-text"),
            results=tuple(result(r) for r in judged),
            agreement=_agreement(judged),
            verified=VERIFIED,
        )

    async def correct(self, appraisal_id: UUID, answer: Correction, actor: Actor) -> None:
        """Save the owner's answer beside the agent's. Raises `LookupError` for an unknown id and
        `BadCorrection`."""
        row = await self._store.appraisal(appraisal_id)
        if row is None:
            raise LookupError(f"no appraisal {appraisal_id}")
        await self._store.correct_appraisal(appraisal_id, _corrected(row, answer), actor.as_str())

    async def _review_numbers(self, document_ids: Sequence[UUID]) -> dict[UUID, int]:
        """The number of each succeeded review among those of its document, from 1."""
        numbers: dict[UUID, int] = {}
        so_far: Counter[UUID] = Counter()
        for run in await self._documents.runs_of(document_ids):
            if run.is_a("review") and run.state == "succeeded":
                so_far[run.document_id] += 1
                numbers[run.id] = so_far[run.document_id]
        return numbers
