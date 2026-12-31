"""The review verb of the agent runner (journey §3; design-review-loop §4 to §6): the review
run, the parts of its prompt (`_REVIEW_PARTS`), its tasks (`_REVIEW_TASKS`), the claims and the
evidence checks, and the review scope.
"""

import asyncio
import difflib
import hashlib
import json
import logging
import re
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Literal
from uuid import UUID, uuid4

from binnacle_core import Decision

from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.engine import (
    AgentSession,
    WebScope,
)
from meridian.application.assistants.examples import Examined, examine
from meridian.application.assistants.groups import (
    Group,
    coherence_groups,
    groups_part,
    touched,
)
from meridian.application.assistants.landed import _blocks, unlanded
from meridian.application.assistants.passes import (
    _BRIEF_TYPES,
    _Passes,
    _quote_rule,
    quotes_decision,
)
from meridian.application.assistants.prompts import (
    _json,
    plan_parent_items_part,
    review_builder_part,
    review_decisions_part,
    review_evidence_part,
    review_executor_part,
    review_no_binnacle_part,
    review_prompt,
    review_web_note,
)
from meridian.application.assistants.sessions import (
    _coherence_findings,
    _Sessions,
    _Sources,
    _tool_limit_item,
    _Verb,
)
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import SourceReads, check_evidence, evidence_changed
from meridian.application.authoring import (
    ChecksFailed,
    DocumentView,
    render_markdown,
)
from meridian.application.authoring.content import item_anchor
from meridian.application.authoring.examples import EXAMPLE_CLASS, Example
from meridian.application.authoring.render import folded, quotable_places, quotable_texts, quoted
from meridian.application.authoring.service import (
    CALL_MARK,
    NOT_CHECKED,
    AuthoringService,
)
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.docmodel import (
    ItemGraph,
    item_graph,
)
from meridian.application.docmodel.evidence import (
    Evidence,
    evidence_in,
    parse_cite,
    without_markers,
)
from meridian.application.docmodel.integration import integration_work_order_section
from meridian.application.identity import agent
from meridian.application.ports import (
    EvidenceCheck,
    ReviewRequestRow,
    RevisionRow,
    RunRow,
    ThreadRow,
)
from meridian.application.sweep import DecisionSweep, is_deciding
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    DocumentType,
    Normalization,
    ReviewItem,
    type_name,
)

logger = logging.getLogger(__name__)

_PILES = ("answered", "asked", "agent-call", "owner", "parent")
#: The first words of the one item that lists the coding agent's calls of a plan review
#: (plan-clarifications §8): the store marks it as the calls list (`CALLS_CLASS`).
CALLS_TITLE = "The agent's calls"
#: The types whose owner-started review has the executor pass first (plan §5.3): a coding
#: agent reads each work order and lists what it would have to guess. The integration plan
#: too, with the TDD as its parent (integration plan spec, "The review").
EXECUTOR_TYPES = frozenset({"plan", "integration-plan"})


def _builder_questions(builder: RunRow | None) -> list[Mapping[str, object]]:
    """The questions of a succeeded builder run (design-review-loop §5); [] for none."""
    if builder is None or builder.state != "succeeded":
        return []
    built = (builder.usage or {}).get("builder")
    questions = built.get("questions") if isinstance(built, Mapping) else None
    return list(questions) if isinstance(questions, list) else []


def _failed_sessions(builder: RunRow) -> list[str]:
    """The work orders whose session of executor pass `builder` gave no list (plan §5.3)."""
    built = (builder.usage or {}).get("builder")
    failed = built.get("failed") if isinstance(built, Mapping) else None
    return [str(f.get("work_order")) for f in failed or () if isinstance(f, Mapping)]


def _builder_sort(
    asked: Sequence[Mapping[str, object]],
    sort: Sequence[Mapping[str, object]],
    texts: Sequence[str],
    rules: Normalization,
    stored: StoredContent,
    doc_type: DocumentType,
    known: Collection[str] = (),
) -> tuple[list[DocFinding], list[dict[str, object]]]:
    """The check of a review's `builder_sort` (§5) and the items it raises. A pile that is
    not for the document's type is `builder-unsorted`: `parent` is for a type of
    `EXECUTOR_TYPES` only (a fault of the design). An `owner` entry of such a type is a gap
    (plan-clarifications §5): it raises a blocking question item for the owner, whose note
    ends with its `home` (`design` or `plan`; else `builder-unsorted`). Each question
    needs one entry (`builder-unsorted`: none, two, an `n` of no question, or an
    `agent-call` with no call); an `answered` quote must be in `texts` (`builder-quote`).
    An `agent-call` raises an advisory `[plannable]` finding with the call, an `owner` a
    blocking one (with its call when it gives one), on the question's block or item id (one
    not in `stored`: the gate section). A `parent` entry (a plan's review, plan §5.3) raises
    a blocking finding with its `parent_item`, which Meridian puts on that item of the
    parent; with no `parent_item` it is `builder-unsorted`. An integration plan asks the owner
    nothing (integration plan spec, "The run"): an `owner` entry is `builder-unsorted` (a gap
    is a `parent` entry, on the TDD), and an `agent-call` raises no item.

    An `asked` entry names in `item` an open item that the document has already (its id is
    in `known`, else `builder-unsorted`): no item is raised (MERIDIAN-121: a new session asks an
    old question in other words). The `agent-call` entries of a type of `EXECUTOR_TYPES` give
    one advisory question item, the list `CALLS_TITLE`, on the gate section: the owner keeps
    the list with one accept."""
    problems: list[tuple[str, str]] = []
    count = {n: sum(e.get("n") == n for e in sort) for n in range(1, len(asked) + 1)}
    problems += [
        ("builder-unsorted", f"question {n} has no entry") for n, c in count.items() if not c
    ]
    problems += [
        ("builder-unsorted", f"question {n} has {c} entries") for n, c in count.items() if c > 1
    ]
    problems += [
        ("builder-unsorted", f"builder_sort names no question {e.get('n')}")
        for e in sort
        if e.get("n") not in count
    ]
    anchors: dict[str, tuple[str, str | None]] = {
        v: (s, None) for s, v in stored.section_headers.items()
    }
    anchors.update({b: (s, a) for b, (s, a, _, _) in _blocks(stored).items()})
    # an item id in place of its block id (final review M4), as `read_items` takes either
    anchors.update({a: (s, a) for s, a, _, _ in _blocks(stored).values() if a and a[0] != "#"})
    gate = next(s.id for s in doc_type.sections if s.role == "gate")
    raised: list[dict[str, object]] = []
    calls: list[str] = []  # of a plan: one list item for them all
    asks_nothing = integration_work_order_section(doc_type) is not None  # no Clarifications
    for e in sort:
        n, pile, call, quote = e.get("n"), e.get("pile"), e.get("call"), e.get("quote")
        if not isinstance(n, int) or count.get(n) != 1:
            continue
        q = asked[n - 1]
        executor = doc_type.id in EXECUTOR_TYPES
        if (pile == "parent" and not executor) or (pile == "owner" and asks_nothing):
            problems.append(
                ("builder-unsorted", f"question {n}: the pile {pile} is not for this document")
            )
            continue
        if pile == "asked":
            if str(e.get("item")) not in known:
                message = (
                    f"question {n}: an asked entry needs the id of an open question or finding"
                    " of this document; for a closed one, give answered with a quote"
                )
                problems.append(("builder-unsorted", message))
            continue
        if pile == "answered":
            if not isinstance(quote, str) or not quoted(quote, texts, rules):
                problems.append(
                    ("builder-quote", f"question {n}: the quote {quote!r} is not in the text")
                )
            continue
        if pile == "agent-call" and not (isinstance(call, str) and call.strip()):
            problems.append(("builder-unsorted", f"question {n}: an agent-call needs its call"))
            continue
        parent_item = e.get("parent_item")
        if pile == "parent" and not (isinstance(parent_item, str) and parent_item.strip()):
            problems.append(
                ("builder-unsorted", f"question {n}: a parent entry needs its parent_item")
            )
            continue
        if pile == "agent-call" and executor:
            asked_, kept = " ".join(str(q.get("question")).split()), " ".join(str(call).split())
            if not asks_nothing:  # the coding agent of an integration plan makes the call
                calls.append(f"{q.get('work_order')}: {asked_}{CALL_MARK}{kept}")
            continue
        asks = pile == "owner" and executor  # a gap: the owner's answer is a clarification
        if asks and e.get("home") not in ("design", "plan"):
            problems.append(
                ("builder-unsorted", f"question {n}: an owner entry needs its home: design or plan")
            )
            continue
        section, item = anchors.get(str(q.get("block")), (gate, None))
        note = f"[plannable] {q.get('question')} {q.get('why')}"
        if isinstance(call, str) and call.strip():
            # an `owner` entry may carry a call too, so the owner can accept it in one reply
            note += f" Proposed call: {call}"
        raised.append(
            {
                "kind": "question" if asks else "finding",  # finding: the classed kind
                "rating": "advisory" if pile == "agent-call" else "blocking",
                **({} if asks else {"class": "missing"}),
                "section": section,
                "item": item,
                "note": note + (f"\n\nHome: {e['home']}" if asks else ""),
                **({"parent_item": parent_item} if pile == "parent" else {}),
                "session": q.get("session"),  # who asked, not the review that sorted
            }
        )
    if calls:
        raised.append(
            {
                "kind": "question",
                "rating": "advisory",
                "section": gate,
                "item": None,
                "note": f"{CALLS_TITLE}\n\nThe coding agent would decide these points itself."
                " Tick the calls that you keep. Meridian writes each kept call into"
                " Clarifications, and its work order names it. To change one, change its"
                " entry there after."
                "\n\n" + "\n".join(f"{k}. {line}" for k, line in enumerate(calls, 1)),
            }
        )
    findings = [
        DocFinding(code=c, section=None, item=None, field=None, message=m) for c, m in problems
    ]
    return findings, raised


@dataclass(frozen=True)
class _Marker:
    """One evidence marker of a `verified` review's revision, at its first place (`section`,
    `item`: the anchor of a finding on it; None: the section header; `block_hash`: the hash
    of that block's text), with the code's result: `current`; `finding` with `thread`, the
    open item of an earlier finding; `note` when the code cannot check it (a finding); or
    none when the review reads it (never verified, or `changed` since its commit). `commit`
    is the source commit checked."""

    cite: Evidence
    section: str
    item: str | None
    block_hash: str
    thread: UUID | None = None
    commit: str | None = None
    result: str | None = None
    note: str | None = None
    changed: bool = False
    record: str | None = None  # a Binnacle cite's record text, for the review to read


#: What a block's hash leaves out: identity, provenance and the cites (`_text_hash`).
_UNHASHED = frozenset({"block_id", "authored_by", "evidence"})


def _text_hash(text: object) -> str:
    """The hash of a block's statements: an item's fields without its block id, author and
    `evidence`, or a narrative block's markdown, each with its markers left out. A cite that
    code attaches (design-review-loop §6) leaves the block's other cites verified."""
    if isinstance(text, Mapping):
        text = json.dumps(
            without_markers({k: v for k, v in text.items() if k not in _UNHASHED}),
            sort_keys=True,
        )
    return hashlib.sha256(str(without_markers(text)).encode()).hexdigest()


def _block_text_hashes(content: StoredContent) -> dict[str, str]:
    """Each block id of `content` with its `_text_hash`."""
    hashes = {str(i["block_id"]): _text_hash(i) for v in content.structured.values() for i in v}
    for blocks in content.narrative.values():
        hashes |= {str(b.block_id): _text_hash(b.markdown) for b in blocks}
    return hashes


def _marker_places(content: StoredContent) -> dict[str, tuple[str, str | None, str]]:
    """Each evidence cite of `content`, once, with the place where it first occurs and the
    hash of that block's text."""
    places: dict[str, tuple[str, str | None, str]] = {}
    hashes = _block_text_hashes(content)
    for section, items in content.structured.items():
        for position, item in enumerate(items, 1):
            for raw in evidence_in(item):
                where = str(item.get("id") or f"#{position}")
                places.setdefault(raw, (section, where, hashes[str(item["block_id"])]))
    for section, blocks in content.narrative.items():
        for block in blocks:
            for raw in evidence_in(block.markdown):
                places.setdefault(raw, (section, None, hashes[str(block.block_id)]))
    return places


def _to_read(markers: Sequence[_Marker]) -> str:
    """One line per marker the review reads: a Git cite with its source's commit (and
    whether its place changed), a Binnacle cite with its record text below it."""
    lines = []
    for m in markers:
        if m.result is not None or m.note is not None:
            continue
        if m.record is not None:
            text = m.record.replace("\n", "\n  ")
            lines.append(f"- {m.cite.raw}, the record as Binnacle holds it:\n  {text}")
        else:
            changed = "; the cited place changed" if m.changed else ""
            lines.append(f"- {m.cite.raw} (the source is now at {m.commit}{changed})")
    return "\n".join(lines)


def _names(note: object, cite: str) -> bool:
    """Whether `note` holds `cite` as a whole cite: `...api.py` is not in `...api.py#L10`, and
    `#L1` is not in `#L12` (an end of sentence may follow it)."""
    edge = r"(?=[.,;:)\]\"'`]*(?:\s|$))"
    return re.search(r"(?<![^\s(\[\"'`])" + re.escape(cite) + edge, str(note)) is not None


def _latest_full(runs: Sequence[RunRow]) -> RunRow | None:
    """The latest succeeded full review of `runs` (one with no stored scope was full), or
    None."""
    fulls = [
        r
        for r in runs
        if r.is_a("review")
        and r.state == "succeeded"
        and (r.usage or {}).get("review_scope", "full") == "full"
    ]
    return max(fulls, key=lambda r: r.started_at, default=None)


def review_scope(
    runs: Sequence[RunRow], requests: Sequence[ReviewRequestRow], threads: Sequence[ThreadRow]
) -> Literal["full", "narrow"]:
    """The scope of the next review (design-review-loop §4): "full" when the document has no
    succeeded full review, an open request has the reason `full` or `parent_changed` (R5), a
    blocking item was raised since the latest succeeded full review started (its own items
    too), or that review raised a new blocking item; else "narrow". A review run with no
    `review_scope` in its usage ran before the scope was stored, and was full. A blocking
    item reopened since that review started counts as raised then. A surprising example does
    not count: it is no fault of the text."""
    latest = _latest_full(runs)
    if latest is None:
        return "full"
    if any(r.completed_at is None and r.reason in ("full", "parent_changed") for r in requests):
        return "full"
    if any(
        t.severity == "blocking"
        and t.class_ != EXAMPLE_CLASS
        and max(t.created_at, t.reopened_at or t.created_at) >= latest.started_at
        for t in threads
    ):
        return "full"
    if (latest.usage or {}).get("new_blocking", 0):
        return "full"
    return "narrow"


def _group_quotes(
    declaration: Declaration, stored: StoredContent, ancestors: Mapping[str, StoredContent]
) -> Callable[[Group, ReviewItem], bool]:
    """Whether a conflict finding quotes a group (design-review-loop §3, §6), as `answered`
    quotes are checked (`quoted`): one of `quote` and `quote_other` from a block of the
    group, the other from a block of the group or from any ancestor (as `_quote_rule`)."""
    whole = [t for content in ancestors.values() for t in quotable_texts(declaration, content)]

    def held(content: StoredContent, blocks: frozenset[str]) -> list[str]:
        narrative = {
            s: tuple(b for b in bs if b.block_id in blocks) for s, bs in content.narrative.items()
        }
        structured = {
            s: tuple(i for i in items if i.get("block_id") in blocks)
            for s, items in content.structured.items()
        }
        update = {"narrative": narrative, "structured": structured}
        return quotable_texts(declaration, content.model_copy(update=update))

    def quotes(group: Group, item: ReviewItem) -> bool:
        if item.quote is None or item.quote_other is None:
            return False
        texts = [t for c in (stored, *ancestors.values()) for t in held(c, group.blocks)]
        rules = declaration.normalization
        one, other = item.quote, item.quote_other
        return any(  # in either order: one quote in the group, the other in it or an ancestor
            quoted(a, texts, rules) and quoted(b, [*texts, *whole], rules)
            for a, b in ((one, other), (other, one))
        )

    return quotes


@dataclass
class _Review:
    """What the tasks of one review run share (`_REVIEW_TASKS`): the facts of the run, and
    what its first prompt read. All of it holds for every attempt of the run."""

    run: RunRow
    sources: _Sources | None
    #: The builder run whose questions this review sorts (design-review-loop §5), or None.
    builder: RunRow | None
    #: The questions of `builder`; [] for none.
    asked: list[Mapping[str, object]]
    scope: Literal["full", "narrow"]
    reviewed_type: DocumentType
    #: The type has the `verified` review criterion: the review gives claims and evidence.
    verified: bool
    #: The end of the run's time cap, in loop time; None: no cap.
    deadline: float | None = None
    #: The completeness pass's checked gaps and its usage: once per run (completeness §3.1);
    #: `_CompletenessTask` sets it.
    complete: tuple[list[dict[str, object]], dict[str, object]] | None = None
    #: The examples of an FRD: once per run; `_ExamplesTask` sets it.
    examined: Examined | None = None
    # The first prompt sets the fields below.
    stored: StoredContent | None = None
    #: The ancestors' content, the parent first: a routed item's (rating); empty with no parent.
    ancestors: list[StoredContent] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    quotes: Callable[[Group, ReviewItem], bool] | None = None
    #: The code's fix-landed findings of a narrow re-check.
    landed: list[ReviewItem] = field(default_factory=list)
    markers: list[_Marker] = field(default_factory=list)
    #: The texts an `answered` quote may come from: the document and every ancestor.
    sort_texts: list[str] = field(default_factory=list)
    #: The ancestors' texts: a routed or conflict quote's (§6).
    far_texts: list[str] = field(default_factory=list)
    #: The folded line of each decision that the first prompt showed, promoted or provisional.
    #: A `conflict` may quote one as its second text.
    decision_texts: list[str] = field(default_factory=list)
    #: The `evidence-required` gaps that need a claim (§6).
    gaps: dict[str, str] = field(default_factory=dict)

    @property
    def content(self) -> StoredContent:
        """The reviewed revision's content."""
        assert self.stored is not None  # the first prompt set it
        return self.stored


@dataclass
class _Turn:
    """One attempt's output of a review run on its way to the store: the tasks change
    `output` in their order."""

    output: dict[str, object]
    attempt: int
    usage: dict[str, object]
    session: AgentSession
    #: The findings of the checks; with one or more, the attempt goes back to the agent.
    found: list[DocFinding] = field(default_factory=list)
    #: The indexes of the items the rating pass may rate (rating-pass §3.2), and of those the
    #: explain session explains.
    rate_at: list[int] = field(default_factory=list)
    explain_at: list[int] = field(default_factory=list)
    #: The offsets of the items that code made as questions for the owner (a plan's gap).
    ask_at: list[int] = field(default_factory=list)
    #: The offset of the list `CALLS_TITLE` that code made, or None.
    calls_at: int | None = None
    #: The surprising examples, by the offset of their item, and the old ones to withdraw.
    examples: dict[int, Example] = field(default_factory=dict)
    withdraw: Collection[UUID] = ()
    #: The number of items when the checks passed: the evidence rows link to these.
    linked: int = 0
    #: The ids of the stored items, in the order of `items`; set by the store.
    threads: list[UUID] = field(default_factory=list)

    @property
    def items(self) -> list[Mapping[str, object]]:
        """The output's new items."""
        new = self.output["new_items"]
        assert isinstance(new, list)  # the schema's shape
        return new

    def add(
        self,
        items: Sequence[Mapping[str, object]],
        *,
        rate: Iterable[int] = (),
        explain: bool = False,
    ) -> None:
        """Append `items` that code made. The rating pass may rate those at an offset in
        `rate`; with `explain`, the explain session explains each one."""
        start = len(self.items)
        self.rate_at += [start + k for k in rate]
        self.ask_at += [start + k for k, i in enumerate(items) if i.get("kind") == "question"]
        for k, i in enumerate(items):
            if i.get("kind") == "question" and str(i.get("note", "")).startswith(CALLS_TITLE):
                self.calls_at = start + k
        if explain:  # not the calls list: it is a list of items, and Accept is its answer
            self.explain_at += [k for k in range(start, start + len(items)) if k != self.calls_at]
        self.output = {**self.output, "new_items": [*self.items, *items]}


class _ReviewTask:
    """One task of a review run's submit (`_ReviewRuns.run_review`). A task has up to four
    steps; the run does each step of every task in the order of `_REVIEW_TASKS`, then the next
    step:

    1. `check`: on the agent's output, before the store. It changes `turn.output` and adds to
       `turn.found`; with a finding, the attempt goes back to the agent and no later step runs.
       A check that cannot go on raises `ChecksFailed` with `turn.found` and its own findings;
       the checks after it do not run in that attempt.
    2. `before_store`: after the checks passed. It can add items or change them (a side
       session). It must not raise for a failure of its own: the review goes on without it.
    3. `stored`: after the review is stored (`turn.threads`). It must not raise.
    4. `after`: after every `stored` step, at the same time as the other tasks' `after`. It
       must not raise.

    A new instance is made for each attempt, so a task keeps its own state between its steps
    on `self`. A task that `on()` refuses does no step.
    """

    #: The key of `usage` that says `{"state": "running"}` from the store until `after` ends
    #: (the page polls on it); None: no such key.
    pending: str | None = None

    def __init__(self, runner: "_ReviewRuns", review: _Review, turn: _Turn) -> None:
        self.runner, self.review, self.turn = runner, review, turn

    def on(self) -> bool:
        """Whether the task runs in this attempt."""
        return True

    async def check(self) -> None:
        """Step 1."""

    async def before_store(self) -> None:
        """Step 2."""

    async def stored(self) -> None:
        """Step 3."""

    async def after(self) -> None:
        """Step 4."""


class _QuoteTask(_ReviewTask):
    """The quote rule (design-review-loop §6) on the agent's items. First: it reads the
    agent's items only and the `claims` that `_ClaimsTask` takes out, and it starts the lists
    of the items to rate and to explain."""

    async def check(self) -> None:
        decl, turn = self.runner._declaration, self.turn
        given_claims = turn.output.get("claims", [])
        assert isinstance(given_claims, list)
        review = self.review
        checked, found = _quote_rule(  # raised with the other findings: one repair turn
            turn.items,
            quotable_texts(decl, review.content),
            review.far_texts,
            decl.normalization,
            [str(c["quote"]) for c in given_claims if c.get("verdict") == "false"],
            review.decision_texts,
        )
        turn.found += found
        turn.output = {**turn.output, "new_items": checked}
        turn.explain_at = list(range(len(checked)))  # the agent's items (§3.2), owner items too
        turn.rate_at = [  # but a conflict with a decision is not rated
            n
            for n, item in enumerate(checked)
            if not quotes_decision(item, review.decision_texts, decl.normalization)
        ]


class _LandedTask(_ReviewTask):
    """The code's fix-landed findings of a narrow re-check (design-review-loop §4)."""

    def on(self) -> bool:
        return bool(self.review.landed)

    async def check(self) -> None:
        self.turn.add([i.model_dump(by_alias=True) for i in self.review.landed])


class _CoherenceTask(_ReviewTask):
    """The self-check's answers (design-review-loop §3): a full review answers every group,
    a narrow one the touched groups."""

    def on(self) -> bool:
        return bool(self.review.groups)

    async def check(self) -> None:
        turn, groups = self.turn, self.review.groups
        given = turn.output["coherence"]
        assert isinstance(given, list)
        turn.found += _coherence_findings(
            groups,
            given,
            {b for g in groups for b in g.blocks},
            may_raise=True,
            items=[ReviewItem.model_validate(i) for i in turn.items],
            quotes=self.review.quotes,
        )
        turn.output = {k: v for k, v in turn.output.items() if k != "coherence"}


class _BuilderSortTask(_ReviewTask):
    """The sort of the builder run's questions (design-review-loop §5): each question sorted
    once; code raises the items, and the builder run gets the counts by pile."""

    def on(self) -> bool:
        return bool(self.review.asked)

    async def check(self) -> None:
        turn, review = self.turn, self.review
        sort = turn.output["builder_sort"]
        assert isinstance(sort, list)
        self.sort: list[Mapping[str, object]] = sort
        problems, raised = _builder_sort(
            review.asked,
            sort,
            review.sort_texts,
            self.runner._declaration.normalization,
            review.content,
            review.reviewed_type,
            await self._known(),
        )
        turn.found += problems
        turn.output = {k: v for k, v in turn.output.items() if k != "builder_sort"}
        executor = review.reviewed_type.id in EXECUTOR_TYPES
        if executor:  # the pass runs at each Review of the owner: an open item is not raised again
            raised = await self._not_open(raised)
        turn.add(
            raised,
            # an `agent-call` item; an `owner` one is blocking by rule (§3.2). A plan's
            # `agent-call` is not rated: a blocking item on a plan would start a fix round
            # for a gap that the plan cannot decide (plan §5.3).
            rate=[k for k, i in enumerate(raised) if i["rating"] == "advisory" and not executor],
            explain=True,
        )

    async def _known(self) -> set[str]:
        """The ids of the items that an `asked` entry can name: each open question or finding
        of the document, and each open one that it raised on an ancestor. A closed item is
        not one: its answer is in the document, so the entry is `answered` with a quote."""
        service, document_id = self.runner._service, self.review.run.document_id
        threads = [
            *await service.threads(document_id),
            *await service.raised_on_parent(document_id),
        ]
        return {
            str(t.id) for t in threads if t.state == "open" and t.kind in ("question", "finding")
        }

    async def _not_open(self, raised: list[dict[str, object]]) -> list[dict[str, object]]:
        """`raised` without each item whose note is the first message of an item that is
        open already, on the document or raised by it on an ancestor."""
        service, document_id = self.runner._service, self.review.run.document_id
        routed = await service.raised_on_parent(document_id)
        open_ = {t.id for t in await service.threads(document_id) if t.state == "open"}
        open_ |= {t.id for t in routed if t.state == "open"}
        messages = list(await service.thread_messages(document_id))
        for home in dict.fromkeys(t.document_id for t in routed):
            messages += await service.thread_messages(home)
        first: dict[object, str] = {}
        for message in messages:
            first.setdefault(message.thread_id, message.body)
        notes = [body for thread, body in first.items() if thread in open_]
        return [i for i in raised if not any(str(i["note"]) in body for body in notes)]

    async def stored(self) -> None:
        builder = self.review.builder
        assert builder is not None  # it has questions
        piles = {p: sum(e.get("pile") == p for e in self.sort) for p in _PILES}
        try:  # the owner sees the trend on the builder run (§5)
            await self.runner._service.add_run_usage(
                builder.id,
                {"builder": {"questions": self.review.asked, "piles": piles, "sort": self.sort}},
            )
        except Exception:
            logger.exception("run %s: the builder counts were not stored", self.review.run.id)


class _ToolLimitTask(_ReviewTask):
    """The finding at the tool cap or the read budget."""

    def on(self) -> bool:
        sources = self.review.sources
        return self.turn.session.tool_limit_reached or (
            sources is not None and sources.budget_reached
        )

    async def check(self) -> None:
        self.turn.add([_tool_limit_item(self.review.reviewed_type)])


class _ClaimsTask(_ReviewTask):
    """The claims and the evidence checks of a type with the `verified` criterion
    (design-review-loop §6): `claims` and `evidence_checks` are the runner's, not the
    service's. After the tasks that add items: a `false` claim needs a new blocking item."""

    def on(self) -> bool:
        return self.review.verified

    async def check(self) -> None:
        turn, review = self.turn, self.review
        claims = turn.output.get("claims", [])
        assert isinstance(claims, list)
        problems, self.attaches = await self.runner._check_claims(
            claims,
            turn.items,
            review.content,
            review.gaps,
            None if review.sources is None else review.sources.reads,
        )
        turn.found += problems
        output = {k: v for k, v in turn.output.items() if k != "claims"}
        try:
            turn.output, self.rows = self.runner._evidence_output(
                review.run, output, review.markers
            )
        except ChecksFailed as failed:
            raise ChecksFailed([*turn.found, *failed.findings]) from None

    async def stored(self) -> None:
        run, turn = self.review.run, self.turn
        try:  # after the run succeeded: a failed insert loses only the rows
            await self.runner._service.evidence.insert_evidence_checks(
                self.rows(turn.threads[: turn.linked])
            )
        except Exception:
            logger.exception("run %s: the evidence rows were not stored", run.id)
        if self.attaches:  # after the review is stored (§6); a failure loses only the attach
            try:
                await self.runner._attach(run, self.attaches, self.review.sources)
            except Exception:
                logger.exception("run %s: the evidence markers were not attached", run.id)


class _CompletenessTask(_ReviewTask):
    """The completeness pass of a full review of a low-level TDD (completeness-pass §3).
    Before `_RatingTask`: the rating pass rates its gaps."""

    def on(self) -> bool:
        review = self.review
        return (
            self.runner._settings.completeness_pass
            and review.scope == "full"
            and review.reviewed_type.id == "low-level-tdd"
        )

    async def before_store(self) -> None:
        turn, review = self.turn, self.review
        if review.complete is None:  # a repeated attempt appends the same gaps (§3.1)
            review.complete = await self.runner._passes.completeness_pass_on(
                review.run, turn.items, review.content, review.deadline
            )
        gaps, turn.usage["complete"] = review.complete
        turn.add(gaps, rate=range(len(gaps)), explain=True)


class _ExamplesTask(_ReviewTask):
    """The surprising examples of an FRD (MERIDIAN-295). Before `_RatingTask`: its session leaves
    the rating pass its time. An example is a question for the owner, so it is not rated and not
    explained. With the switch off, the task only withdraws the examples that are out of date."""

    def on(self) -> bool:
        return self.review.reviewed_type.id == "frd"

    async def before_store(self) -> None:
        turn, review, runner = self.turn, self.review, self.runner
        if review.examined is None:  # a repeated attempt has the same examples
            review.examined = await examine(
                runner._passes,
                review.run,
                review.content,
                turn.items,
                review.deadline,
                runner._settings.examples_pass,
            )
        done = review.examined
        if done.usage is not None:
            turn.usage["examples"] = done.usage
        turn.examples = dict(enumerate(done.examples, len(turn.items)))
        turn.withdraw = done.withdraw
        turn.add(done.items())


class _RatingTask(_ReviewTask):
    """The rating pass (rating-pass §3): before the count and the store; the order of the
    items stays (§3.1)."""

    def on(self) -> bool:
        return self.runner._settings.rating_pass

    async def before_store(self) -> None:
        turn, review = self.turn, self.review
        rated, turn.usage["rating"] = await self.runner._passes.rating_pass_on(
            turn.items, turn.rate_at, review.content, review.ancestors, review.deadline
        )
        turn.output = {**turn.output, "new_items": rated}


class _ExplainTask(_ReviewTask):
    """The explain session (readable-items §3): after the store and the rating (§3.1); the
    page polls until it ends (§3.5)."""

    pending = "explain"

    def on(self) -> bool:
        return self.runner._settings.explain_pass

    async def after(self) -> None:
        turn, review = self.turn, self.review
        await self.runner._passes.explain_pass_on(
            review.run,
            turn.items,
            turn.explain_at,
            turn.threads,
            review.content,
            review.ancestors,
            review.sort_texts,
            review.deadline,
        )


class _OwnerBriefTask(_ReviewTask):
    """The owner brief session of a TDD or a low-level TDD (owner-brief §3.1). It reads no
    item: at the same time as the explain session."""

    pending = "owner_brief"

    def on(self) -> bool:
        return (
            self.runner._settings.owner_brief_pass and self.review.reviewed_type.id in _BRIEF_TYPES
        )

    async def after(self) -> None:
        review = self.review
        await self.runner._passes.owner_brief_pass_on(review.run, review.content, review.deadline)


#: The tasks of a review run's submit, in their order. To change what a review does, change
#: this list: `_ReviewTask` says what each step may do, and each task's docstring says which
#: order it needs. Two tasks have a fixed place: `_QuoteTask` is the first check (it reads the
#: agent's items only), and `_ClaimsTask` is the last check (it reads every added item, and
#: it can raise).
_REVIEW_TASKS: tuple[type[_ReviewTask], ...] = (
    _QuoteTask,
    _LandedTask,
    _CoherenceTask,
    _BuilderSortTask,
    _ToolLimitTask,
    _ClaimsTask,
    _CompletenessTask,
    _ExamplesTask,
    _RatingTask,
    _ExplainTask,
    _OwnerBriefTask,
)


@dataclass
class _ReviewContext:
    """What the parts of one review prompt read, beside what `_Review` holds."""

    runner: "_ReviewRuns"
    review: _Review
    view: DocumentView
    stored: StoredContent
    graph: ItemGraph
    web: WebScope | None
    #: A plan's parent type: its low-level TDD, or an integration plan's TDD; else None.
    plan_parent: str | None


class _ReviewPart:
    """One part of the first prompt of a review, after the base prompt: an entry of
    `_REVIEW_PARTS`."""

    def __init__(self, context: _ReviewContext) -> None:
        self._context = context

    async def text(self) -> str | None:
        """The text of the part; None: this prompt does not have it."""
        raise NotImplementedError


class _SourcesPart(_ReviewPart):
    async def text(self) -> str | None:
        sources = self._context.review.sources
        return None if sources is None else sources.part(review=True)


class _EvidencePart(_ReviewPart):
    """The evidence to read and the statements that need a cite; it sets `review.markers`."""

    async def text(self) -> str | None:
        runner, review = self._context.runner, self._context.review
        if not review.verified:
            return None
        sources, document_id = review.sources, review.run.document_id
        review.markers[:] = await runner._markers(
            self._context.stored,
            None if sources is None else sources.reads,
            await runner._service.evidence.verified_evidence(document_id),
            await runner._service.evidence.open_evidence_findings(document_id),
        )
        texts = []
        if to_read := _to_read(review.markers):
            texts.append(review_evidence_part(to_read))
        if review.gaps:
            held = _blocks(self._context.stored)
            lines = "\n".join(
                f"- {held[b][1] or b} {f} ({held[b][0]})" for b, f in review.gaps.items()
            )
            texts.append(
                "Statements that need a cite (the item, the field and its section;"
                " give each a claim, true or false):\n" + lines
            )
        return "\n\n".join(texts) or None


class _DecisionsPart(_ReviewPart):
    async def text(self) -> str | None:
        runner, document = self._context.runner, self._context.view.document
        deciding = is_deciding(runner._declaration.document_type(document.doc_type))
        return await runner._decisions_part(
            self._context.review, document.id, deciding and document.stream == "design"
        )


class _WebNotePart(_ReviewPart):
    async def text(self) -> str | None:
        return None if self._context.web is None else review_web_note()


class _ParentItemsPart(_ReviewPart):
    async def text(self) -> str | None:
        if self._context.view.document.doc_type != "low-level-tdd":
            return None
        sessions = self._context.runner._sessions
        return await sessions.parent_items(self._context.review.run.document_id)


class _RoutedItemsPart(_ReviewPart):
    """A plan's review: the items that it raised on its parent."""

    async def text(self) -> str | None:
        plan_parent = self._context.plan_parent
        if plan_parent is None:
            return None
        sessions = self._context.runner._sessions
        routed = await sessions.routed_items(self._context.review.run.document_id)
        return plan_parent_items_part(routed, plan_parent)


class _GroupsPart(_ReviewPart):
    async def text(self) -> str | None:
        groups = self._context.review.groups
        if not groups:
            return None
        return (
            "Coherence groups (the group id, its kind and the ids of its blocks; a"
            " component group is the child preview of that component):\n"
            + groups_part(groups, self._context.graph)
        )


class _QuestionsPart(_ReviewPart):
    """The questions that the review sorts (`builder_sort`)."""

    async def text(self) -> str | None:
        asked, plan_parent = self._context.review.asked, self._context.plan_parent
        if not asked:
            return None
        listed = _json(
            [
                {"n": n, **{k: v for k, v in q.items() if k != "session"}}  # no id in a prompt
                for n, q in enumerate(asked, 1)
            ]
        )
        if plan_parent is not None:  # a plan's questions come from the executor pass (plan §5.3)
            return review_executor_part(listed, plan_parent)
        return review_builder_part(listed)


#: The parts after the base prompt, in their order there.
_REVIEW_PARTS: tuple[type[_ReviewPart], ...] = (
    _SourcesPart,
    _EvidencePart,
    _DecisionsPart,
    _WebNotePart,
    _ParentItemsPart,
    _RoutedItemsPart,
    _GroupsPart,
    _QuestionsPart,
)


class _ReviewRuns:
    """The review run and what only it reads and checks: an object that the runner holds.

    `sweep` reads the provisional decisions of Binnacle and `decisions` selects the promoted ones
    for a document (None: no Binnacle); `settings` gives the limits of each verb
    and the four switches that turn the side passes of a review on. Concurrency: it keeps no state
    of a run, so the reviews of different documents can run at the same time.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        sessions: _Sessions,
        passes: _Passes,
        sweep: DecisionSweep | None,
        decisions: RunDecisions | None,
        settings: RunnerSettings,
    ) -> None:
        self._service = service
        self._declaration = declaration
        self._sessions = sessions
        self._passes = passes
        self._sweep = sweep
        self._decisions = decisions
        self._settings = settings

    async def _decisions_part(self, review: _Review, document_id: UUID, a_design: bool) -> str:
        """The `review_decisions_part` of a review prompt; only a design that decides (a TDD
        or a low-level TDD) has the lines of what the review cannot check. It sets the decision
        texts of `review`."""
        not_checked = "\n".join(f"- {line}" for line in NOT_CHECKED) if a_design else ""
        if self._sweep is None or self._decisions is None:
            return review_no_binnacle_part(not_checked)
        promoted = await self._decisions.for_document(document_id)
        provisional = await self._sweep.provisional()

        def lines(decisions: list[Decision]) -> str:
            return "\n".join(decision_line(d) for d in decisions)

        review.decision_texts = [
            folded(decision_line(d), self._declaration.normalization)
            for d in (*promoted, *provisional)
        ]
        return review_decisions_part(lines(promoted), lines(provisional), not_checked)

    async def _markers(
        self,
        content: StoredContent,
        reads: SourceReads | None,
        verified: Mapping[tuple[str, str | None], str | None],
        open_findings: Mapping[tuple[str, str | None], UUID],
    ) -> list[_Marker]:
        """The evidence markers of `content` with the code's result (design-evidence §1.4
        rule 2; owner ruling 2026-11-26, verify each cite once), each keyed on (cite, hash of
        the text of its block): a key in `verified` (a review found it true, at the commit
        given) is `current` while its place is unchanged since that commit at the run's
        commit of its source (a Binnacle record does not change); a key in `open_findings`
        is `finding` on that open item, not read again; any other cite goes to the review, a
        Binnacle cite with its record text. A cite the code cannot check or read (an old form)
        gets `note`, the text of its blocking finding. A Sextant cite is left out. When one
        marker of a block is to read, every `current` marker of that block is read too."""
        markers = []
        for raw, (section, item, block_hash) in _marker_places(content).items():
            key = (raw, block_hash)
            try:
                cite = parse_cite(raw)
            except ValueError as exc:  # a cite the code cannot read is a blocking finding too
                bad = _Marker(
                    Evidence(raw, "git", None, None, None, None, None), section, item, block_hash
                )
                if (thread := open_findings.get(key)) is not None:
                    markers.append(replace(bad, result="finding", thread=thread))
                else:
                    markers.append(replace(bad, note=f"evidence-form: {exc}."))
                continue
            marker = _Marker(cite, section, item, block_hash)
            if (thread := open_findings.get(key)) is not None:
                markers.append(replace(marker, result="finding", thread=thread))
                continue
            if cite.kind == "binnacle":
                if self._sweep is None:
                    note = f"{raw}: Binnacle is not connected, so the record is not checked."
                elif (text := await self._sweep.record_text(str(cite.record_id))) is not None:
                    result = "current" if key in verified else None
                    markers.append(replace(marker, result=result, record=text))
                    continue
                else:
                    note = f"{raw} names no record that Binnacle holds."
                markers.append(replace(marker, note=note))
            elif cite.kind == "git":
                names = [n for n, r in (reads.remotes if reads else {}).items() if r == cite.remote]
                if reads is None or not names:
                    note = (
                        f"{raw} names a source that this review did not read, so it is not checked."
                    )
                    markers.append(replace(marker, note=note))
                    continue
                path, commit = reads.sources[names[0]]
                try:
                    changed = await evidence_changed(path, cite, commit, verified.get(key))
                except ValueError as exc:
                    markers.append(replace(marker, commit=commit, note=f"{raw}: {exc}."))
                    continue
                skip = key in verified and not changed
                markers.append(
                    replace(
                        marker, commit=commit, result="current" if skip else None, changed=changed
                    )
                )
        # One cite of a block to read: read every cite of that block (design-review-loop §6).
        reread = {
            (m.section, m.item, m.block_hash)
            for m in markers
            if m.result is None and m.note is None
        }
        return [
            replace(m, result=None)
            if m.result == "current" and (m.section, m.item, m.block_hash) in reread
            else m
            for m in markers
        ]

    async def _check_claims(
        self,
        claims: Sequence[Mapping[str, object]],
        new_items: Sequence[Mapping[str, object]],
        stored: StoredContent,
        gaps: Mapping[str, str],
        reads: SourceReads | None,
    ) -> tuple[list[DocFinding], list[tuple[str, str, Evidence]]]:
        """The findings on a review's `claims` (design-review-loop §6), and the attaches of
        its true ones, each (block id, quote, cite). A quote is in the text of one block or
        field of `stored` (`claim-quote`; a true one in one block only, a gap block first); a
        `cited` claim's block holds a marker, and the cite of a `true` or `false` claim passes
        the save check of an agent's cite (`claim-cite`); a new blocking item quotes each
        `false` claim and names its cite in its note (`claim-unraised`); a true cite that its
        block holds already is not attached again; each block of `gaps` has a true or false claim
        (`claim-missing`, owner ruling 2026-11-26)."""
        rules = self._declaration.normalization
        places = quotable_places(self._declaration, stored)
        blocks = _blocks(stored)

        problems: list[DocFinding] = []

        def problem(code: str, message: str) -> None:
            problems.append(
                DocFinding(code=code, section=None, item=None, field=None, message=message)
            )

        attaches: list[tuple[str, str, Evidence]] = []
        claimed: set[str] = set()
        for n, claim in enumerate(claims, 1):
            where, quote, verdict = f"claim {n}", str(claim["quote"]), claim["verdict"]
            raw = str(claim.get("cite") or "").strip()
            text = folded(quote, rules)  # backticks do not count, as for `quoted`
            held = list(
                dict.fromkeys(b for b, _, t in places if text and text in t.replace("`", ""))
            )
            if not held:
                problem(
                    "claim-quote",
                    f"{where}: the quote {quote!r} is not in the text of one block or field",
                )
                continue
            if verdict == "cited":
                if not any(evidence_in(blocks[b][2]) for b in held if b in blocks):
                    problem(
                        "claim-cite",
                        f"{where}: the block of {quote!r} holds no [evidence: …] marker;"
                        " answer true with the cite that you read, or false",
                    )
                continue
            if not raw:
                problem("claim-cite", f"{where}: a {verdict} claim needs the cite that you read")
                continue
            target = [b for b in held if b in gaps] or held
            if verdict == "true" and len(target) > 1:
                problem(
                    "claim-quote", f"{where}: {quote!r} is in more than one block; quote more words"
                )
                continue
            try:
                evidence = parse_cite(raw)
            except ValueError as exc:
                problem("claim-cite", f"{where}: {exc}")
                continue
            refused = await check_evidence(
                [{"section": None, "markdown": f"[evidence: {raw}]"}],
                reads,
                DESCRIBE_SECTION,
                stored={},
                binnacle_ids=None if self._sweep is None else self._sweep.exists,
            )
            for f in refused:
                problem("claim-cite", f"{where}: {f.message}")
            if refused:
                continue
            if verdict == "false":  # a blocking finding with the cite (owner rule)
                claimed.update(held)
                if not any(
                    i.get("rating") == "blocking"
                    and _names(i.get("note"), raw)
                    and (q := folded(i.get("quote"), rules))
                    and (text in q or q in text)
                    for i in new_items
                ):
                    problem(
                        "claim-unraised",
                        f"{where} is false, but no new blocking item quotes {quote!r} with"
                        f" {raw} in its note: raise that finding",
                    )
                continue
            claimed.add(target[0])
            if raw not in evidence_in(blocks[target[0]][2]):  # a cite held is not attached again
                attaches.append((target[0], quote, evidence))
        for block, gap_field in gaps.items():
            if block not in claimed:
                label = blocks[block][1] if block in blocks else block
                problem(
                    "claim-missing",
                    f"{label} {gap_field} states a fact about today and has no cite: add a"
                    " claim on it, true with the cite that you read, or false with a finding",
                )
        return problems, attaches

    def _evidence_output(
        self, run: RunRow, output: Mapping[str, object], markers: Sequence[_Marker]
    ) -> tuple[dict[str, object], Callable[[list[UUID]], list[EvidenceCheck]]]:
        """The review output with the code's findings added and `evidence_checks` taken out,
        and the rows of `markers` given the new items' thread ids. A marker with an open
        finding item links to it. Raises `ChecksFailed` when a listed marker has no answer, or
        the answer `finding` and no new item that cites it."""
        given = output.get("evidence_checks", [])
        assert isinstance(given, list)  # the schema's shape
        answers = {str(a["evidence"]): str(a["result"]) for a in given}
        new = list(output["new_items"])  # type: ignore[call-overload]
        new += [
            {
                "kind": self._declaration.classed_kind,
                "rating": "blocking",
                "class": "missing",
                "section": m.section,
                "item": m.item,
                "note": m.note,
            }
            for m in markers
            if m.note is not None
        ]
        results, problems = [], []
        for m in markers:
            raw = m.cite.raw
            result = "finding" if m.note is not None else m.result or answers.get(raw)
            if result is None:
                problems.append(
                    f"{raw} is listed to read; add its answer to evidence_checks:"
                    " verified or finding"
                )
            elif result == "verified" and m.changed:
                result = "changed-true"  # true again after its place changed
            elif (
                result == "finding"
                and m.thread is None
                and not any(_names(i["note"], raw) for i in new)
            ):
                problems.append(
                    f"{raw} has the answer finding, but no new item cites it in its note"
                )
            results.append(result)
        if problems:
            raise ChecksFailed(
                [
                    DocFinding(
                        code="evidence-answer", section=None, item=None, field=None, message=p
                    )
                    for p in problems
                ]
            )
        out = {k: v for k, v in output.items() if k != "evidence_checks"}

        def rows(threads: list[UUID]) -> list[EvidenceCheck]:
            def thread(m: _Marker) -> UUID:
                if m.thread is not None:
                    return m.thread
                raw = m.cite.raw
                return next(t for i, t in zip(new, threads, strict=True) if _names(i["note"], raw))

            return [
                EvidenceCheck(
                    id=uuid4(),
                    document_id=run.document_id,
                    revision_id=run.base_revision_id,  # type: ignore[arg-type]  # a review's is set
                    run_id=run.id,
                    evidence=m.cite.raw,
                    kind=m.cite.kind,
                    remote=m.cite.remote,
                    commit_cited=m.cite.commit,
                    path=m.cite.path,
                    lines=m.cite.lines,
                    record_id=m.cite.record_id,
                    commit_checked=m.commit,
                    result=str(result),
                    thread_id=thread(m) if result == "finding" else None,
                    block_hash=m.block_hash,
                )
                for m, result in zip(markers, results, strict=True)
            ]

        return {**out, "new_items": new}, rows

    async def _attach(
        self, run: RunRow, attaches: Sequence[tuple[str, str, Evidence]], sources: _Sources | None
    ) -> None:
        """Attach the cites of review run `run`'s true claims in one revision, and write a
        `verified` row for each, with the hash of its block in that revision (§6)."""
        revision = await self._service.evidence.attach_evidence(
            run.document_id, run.id, [(b, q, e.raw) for b, q, e in attaches]
        )
        assert revision is not None  # `attaches` is not empty
        hashes = _block_text_hashes(StoredContent.model_validate(revision.content))
        reads = None if sources is None else sources.reads

        def commit(e: Evidence) -> str | None:
            at = [
                c
                for n, (_, c) in (reads.sources.items() if reads else ())
                if reads is not None
                and reads.remotes[n] == e.remote
                and c.startswith(str(e.commit))
            ]
            return at[0] if at else None

        await self._service.evidence.insert_evidence_checks(
            [
                EvidenceCheck(
                    id=uuid4(),
                    document_id=run.document_id,
                    revision_id=revision.id,
                    run_id=run.id,
                    evidence=e.raw,
                    kind=e.kind,
                    remote=e.remote,
                    commit_cited=e.commit,
                    path=e.path,
                    lines=e.lines,
                    record_id=e.record_id,
                    commit_checked=commit(e),
                    result="verified",
                    thread_id=None,
                    block_hash=hashes[block],
                )
                for block, _, e in attaches
            ]
        )

    async def _narrow(
        self,
        review: _Review,
        since: RunRow,
        stored: StoredContent,
        ancestors: Mapping[str, StoredContent],
        graph: ItemGraph,
    ) -> tuple[frozenset[str], str]:
        """The slice of a narrow re-check since full review `since` (§4) and its changed part;
        it narrows `review.groups` and sets `review.landed`. The caller sets `review.gaps`
        first: a gap's block is in the slice."""
        document_id = review.run.document_id
        assert since.base_revision_id is not None  # a review's is set
        changed = await self._service.changed_since(document_id, since.base_revision_id)
        old = item_graph(
            self._declaration,
            await self._service.stored_revision(since.base_revision_id),
            ancestors,
        )
        # A removed block's neighbours are read where it was.
        touch = changed | (old.hop(changed - stored.block_ids()) & stored.block_ids())
        review.groups[:] = touched(review.groups, touch)
        threads = await self._service.threads(document_id)
        full = (
            graph.hop(touch)
            | {t.block_id for t in threads if t.state == "open"}
            | frozenset(review.gaps)  # a gap is claimed in a narrow re-check too
        )
        by_block = {b: i for g in (old, graph) for i, b in g.ids.items()}
        changed_part = _json(sorted(by_block.get(b, b) for b in changed))
        fixes = await self._service.answer_fixes_since(document_id, since.started_at)
        accepted = [
            v.row
            for v in await self._service.suggestions(document_id)
            if v.row.state == "accepted"
            and v.row.decided_at is not None
            and v.row.decided_at >= since.started_at
        ]
        bases = {
            r: await self._service.stored_revision(r)
            for r in {s.base_revision_id for s in [*(f for f, _ in fixes), *accepted]}
        }
        first: dict[UUID, str] = {}
        for m in await self._service.thread_messages(document_id):
            first.setdefault(m.thread_id, m.body)
        # A finding raised before, in any state (a rejected one too), is not raised again.
        raised = {(t.block_id, first.get(t.id)) for t in threads}
        review.landed = [
            i.model_copy(update={"kind": self._declaration.classed_kind})
            for i in unlanded(fixes, accepted, stored, bases, self._declaration.normalization)
            if (item_anchor(stored, i), i.note) not in raised
        ]
        return full, changed_part

    async def _context(
        self, review: _Review, web: WebScope | None
    ) -> tuple[_ReviewContext, Mapping[str, StoredContent]]:
        """What the first prompt reads of the document, and its ancestors (the parent first);
        it sets the fields of `review` that the answer reads."""
        run = review.run
        view = await self._service.document_view(run.document_id)
        # The run lock: nothing saves between `start_review` and here.
        assert view.latest_revision is not None
        stored = StoredContent.model_validate(view.latest_revision.content)
        ancestors = await self._service.ancestors(run.document_id)
        graph = item_graph(self._declaration, stored, ancestors)
        review.groups[:] = coherence_groups(self._declaration, stored, ancestors, graph)
        review.quotes = _group_quotes(self._declaration, stored, ancestors)
        review.stored = stored
        review.ancestors = list(ancestors.values())
        review.sort_texts = [  # the document and every ancestor (the FRD's ACs too)
            t for c in (stored, *ancestors.values()) for t in quotable_texts(self._declaration, c)
        ]
        review.far_texts = [
            t for c in ancestors.values() for t in quotable_texts(self._declaration, c)
        ]
        if review.verified:
            review.gaps.clear()
            review.gaps.update(await self._service.evidence.evidence_gaps(run.document_id))
        plan_parent = (  # a plan's parent: its low-level TDD, or an integration plan's TDD
            self._declaration.document_type(view.document.doc_type).parent
            if view.document.doc_type in EXECUTOR_TYPES
            else None
        )
        context = _ReviewContext(self, review, view, stored, graph, web, plan_parent)
        return context, ancestors

    async def _first_prompt(
        self, review: _Review, since: RunRow | None, web: WebScope | None
    ) -> tuple[str, _Verb]:
        """The prompt of attempt 1 and its verb; with `since`, a narrow re-check's."""
        run = review.run
        context, ancestors = await self._context(review, web)
        view, stored, graph = context.view, context.stored, context.graph
        full: frozenset[str] | None = None  # a narrow re-check's slice (§4); None: all
        changed_part = "full"
        if since is not None:
            full, changed_part = await self._narrow(review, since, stored, ancestors, graph)
        requests = [
            {"reason": r.reason, "item": None if r.thread_id is None else str(r.thread_id)}
            for r in await self._service.review_requests(run.document_id)
            if r.completed_at is None
        ]
        document = render_markdown(self._declaration, view.document.title, stored, full=full)
        parent_diff = await self._parent_diff(run.document_id, requests)
        # Every part after the document is built first: the size rule weighs them all.
        tail = ["\n\n" + t for part in _REVIEW_PARTS if (t := await part(context).text())]
        shown_items, parent = await self._sessions.fit_first(
            view.document,
            stored,
            [
                document,
                _json(requests),
                parent_diff or "",
                changed_part,
                review_prompt("", "", "", "", None if parent_diff is None else "", ""),
                *tail,
            ],
            f"run {run.id}",
            full,
            verb="review",
        )
        prompt = review_prompt(
            document, shown_items, _json(requests), parent, parent_diff, changed_part
        )
        prompt += "".join(tail)
        return prompt, self._sessions.verb(
            "review",
            view.document.doc_type,
            coherence=bool(review.groups),
            builder=bool(review.asked),
        )

    @staticmethod
    def _note_usage(
        review: _Review,
        follows: str | None,
        new_items: Sequence[Mapping[str, object]],
        usage: dict[str, object],
    ) -> None:
        """The run's usage that code adds to a turn that passed its checks. `new_items`: with no
        surprising example."""
        builder, scope = review.builder, review.scope
        usage["review_scope"] = scope
        if follows is not None:
            usage[follows] = {"state": "running"}
        if builder is not None and builder.state == "failed":  # the page shows it (§5)
            usage["result"] = (
                f"The builder pass failed: {builder.reason}. The review ran without the"
                " planner's questions."
            )
        elif builder is not None and (lost := _failed_sessions(builder)):
            usage["result"] = (  # an executor pass: some work orders have no questions
                f"The executor pass gave no questions for {', '.join(lost)}: its session"
                " failed. The review ran without them. Select Review to try again."
            )
        usage["new_blocking"] = sum(
            i.get("rating") == "blocking" and not i.get("parent_item") for i in new_items
        )
        if scope == "narrow":
            advisory = sum(
                i.get("rating") == "advisory" and not i.get("parent_item") for i in new_items
            )
            usage["result"] = (
                f"Narrow re-check: {usage['new_blocking']} blocking; {advisory} advisory"
                " listed (not required for Ratify)"
            )

    async def _submit(
        self,
        review: _Review,
        follows: str | None,
        output: Mapping[str, object],
        attempt: int,
        usage: dict[str, object],
        session: AgentSession,
    ) -> None:
        """Check the output of one turn with the tasks and store it; `ChecksFailed` sends it
        back."""
        run = review.run
        turn = _Turn(dict(output), attempt, usage, session)
        tasks = [t for t in (make(self, review, turn) for make in _REVIEW_TASKS) if t.on()]
        for task in tasks:  # the agent's items first: every code item is added after (§6)
            await task.check()
        if turn.found:
            raise ChecksFailed(turn.found)
        turn.linked = len(turn.items)  # the items the evidence rows link: gaps come after
        for task in tasks:
            await task.before_store()
        own = [i for n, i in enumerate(turn.items) if n not in turn.examples]
        self._note_usage(review, follows, own, usage)
        for task in tasks:
            if task.pending is not None:
                usage[task.pending] = {"state": "running"}
        turn.threads = await self._service.apply_review(
            run.document_id,
            turn.output,
            agent(),
            run_id=run.id,
            attempts=attempt,
            usage=usage,
            started_at=run.started_at,
            questions=turn.ask_at,
            calls=turn.calls_at,
            examples=turn.examples,
            withdraw=turn.withdraw,
        )
        for task in tasks:
            await task.stored()
        await asyncio.gather(*(task.after() for task in tasks))

    async def run_review(
        self,
        run: RunRow,
        sources: _Sources | None = None,
        builder: RunRow | None = None,
        *,
        follows: str | None = None,
    ) -> RunRow:
        """Do the work of review run `run`, as `run_prd_draft` does, with the verb of the
        document's type. Attempt 1 sends the latest revision with its block markers, its
        parent's, every item with its state, reason, replies and reopen, and the open
        review requests (journey §3, full context); an illegal target or a quote not in
        the text goes back as a finding, as failed checks do. With `sources`, as
        `run_revise`: the read tools, the time cap and the tool-limit finding. A TDD or low-level TDD
        review gets the web search of `_Sessions.open_web`. After the builder run `builder` (§5),
        the prompt lists its questions and the output sorts each one (`builder_sort`): code
        raises the `[plannable]` items and adds the counts by pile to the builder run's usage.
        With `follows`, the caller starts another run when this one has ended: the run's usage
        gets `{follows: {"state": "running"}}` in the transaction that ends it, so the page
        keeps polling in the gap (the review-fix loop, plan §5.5)."""
        try:  # outside `_Sessions.attempts`, so a failed read must fail the run here
            doc = (await self._service.document_view(run.document_id)).document
        except Exception as exc:  # noqa: BLE001 - as in `_Sessions.attempts`
            return await self._sessions.fail(run, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        web = (
            self._sessions.open_web("review") if doc.doc_type in ("tdd", "low-level-tdd") else None
        )
        verified = any(
            c.id == "verified"
            for c in self._declaration.document_type(doc.doc_type).review_criteria
        )
        try:
            runs = [r for r in await self._service.runs_for(run.document_id) if r.id != run.id]
            scope = review_scope(
                runs,
                await self._service.review_requests(run.document_id),
                await self._service.threads(run.document_id),
            )
        except Exception as exc:  # noqa: BLE001 - as the read above
            return await self._sessions.fail(run, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        since = _latest_full(runs) if scope == "narrow" else None
        review = _Review(
            run,
            sources,
            builder,
            _builder_questions(builder),
            scope,
            self._declaration.document_type(doc.doc_type),
            verified,
        )

        time_cap = limits_for(self._settings.limits, run.verb).time_cap_seconds
        # The review's cap starts in `_Sessions.attempts`, a little later: the rater's time is
        # not more.
        review.deadline = None if time_cap is None else asyncio.get_running_loop().time() + time_cap
        return await self._sessions.attempts(
            run,
            partial(self._first_prompt, review, since, web),
            partial(self._submit, review, follows),
            sources,
            web,
        )

    async def _parent_diff(
        self, document_id: UUID, requests: list[dict[str, str | None]]
    ) -> str | None:
        """The unified diff of the parent's rendered markdown that a `parent_changed`
        request asks about; None when no open request has that reason."""
        if not any(r["reason"] == "parent_changed" for r in requests):
            return None
        doc = await self._service.document_view(document_id)
        assert doc.document.parent_id is not None  # only a child has such a request
        parent = (await self._service.document_view(doc.document.parent_id)).document
        old, new = await self._service.parent_diff_revisions(document_id)

        def lines(rev: RevisionRow) -> list[str]:
            stored = StoredContent.model_validate(rev.content)
            return render_markdown(self._declaration, parent.title, stored).splitlines()

        name = type_name(parent.doc_type)
        return "\n".join(
            difflib.unified_diff(
                lines(old),
                lines(new),
                fromfile=f"{name} revision {old.seq}",
                tofile=f"{name} revision {new.seq}",
                lineterm="",
            )
        )
