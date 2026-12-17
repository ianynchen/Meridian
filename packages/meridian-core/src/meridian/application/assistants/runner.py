"""The agent runner for the PRD draft, revise, review, extract, detail, describe, options,
design and design-details verbs: one agent run, the repair loop and its outcome (journey §2,
§3, §6; high-level TDD §2 to §4).

A run takes the document's run lock (`start_run`) and ends in exactly one of two ways:
its result is stored and the run `succeeded` in one transaction (`submit_draft`,
`submit_suggestions`, `apply_review` or `submit_extraction` with the run id), or the run
`failed` with a reason and nothing is stored (`fail_run`). Either way releases the lock.

`DraftRunner` has the builder run, every `start_*`, the background tasks and the chain between
runs. It holds one object for each other part, and each object gets what it reads when it is
made: the shared session code (`_sessions`, `sessions.py`: the repair loop and what every verb
shares), the side passes (`_passes`, `passes.py`), and one object for each group of verbs:
`_ReviewRuns` (`review.py`), `_ReviseRuns` (`revise.py`), `_ConsistencyRuns` (`consistency.py`)
and `_ShortRuns` (`verbs.py`). The modules have an order: `sessions`, `passes`, the four verb
modules (which do not use each other), `runner`; a module uses only the modules before it.
"""

import asyncio
import logging
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Coroutine,
    Mapping,
    Sequence,
)
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from binnacle_core import Actor

from meridian.application.assistants.actions.content import (
    DELTA_SECTION,
    DESCRIBE_SECTION,
    SUMMARY_SECTION,
)
from meridian.application.assistants.actions.details import details_phase
from meridian.application.assistants.actions.low_level import PROVEN_ELSEWHERE, SCENARIOS_SECTION
from meridian.application.assistants.actions.table import is_run, limits_for
from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    Limits,
    ReadBudget,
    ToolNotAllowed,
    size_for,
)
from meridian.application.assistants.consistency import (
    Stale,
    _ConsistencyRuns,
    _latest_review,
)
from meridian.application.assistants.engine import (
    AgentEngine,
    AgentSession,
    WebScope,
)
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.lookups import (
    unchecked_facts,
)
from meridian.application.assistants.passes import _Passes
from meridian.application.assistants.prompts import (
    answer_note,
    builder_prompt,
    builder_retry_prompt,
    builder_system,
    consistency_fix_note,
    describe_note,
    design_details_note,
    design_note,
    details_note,
    integration_plan_note,
    low_level_design_note,
    open_prompt_record,
    options_note,
    plan_fix_note,
    plan_note,
    prompt_record,
    repair_prompt,
)
from meridian.application.assistants.research_check import _ResearchChecks
from meridian.application.assistants.research_run import LOCAL_SUBJECTS, _ResearchRuns
from meridian.application.assistants.review import (
    EXECUTOR_TYPES,
    _latest_full,
    _ReviewRuns,
)
from meridian.application.assistants.revise import _ReviseRuns
from meridian.application.assistants.sessions import (
    _built,
    _has_describe_section,
    _json,
    _log_escaped,
    _Sessions,
    _Sources,
    _Verb,
    source_lines,
)
from meridian.application.assistants.sources import (
    SourceReads,
    remote_commit,
)
from meridian.application.assistants.system_review import _SystemReviewRuns
from meridian.application.assistants.verbs import (
    _ShortRuns,
)
from meridian.application.authoring import (
    FIX_VERB,
    RESEARCH_SECTION,
    RESEARCH_SKIP_VERB,
    RESEARCH_VERB,
    AuthoringService,
    detail_sections,
    only_research,
    render_markdown,
    research_refusal,
)
from meridian.application.docmodel import (
    builder_schema,
    choice_section,
    describe_checks,
    settle_section,
    work_order_section,
)
from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.integration import (
    integration_work_order_section,
    operation_builders,
)
from meridian.application.docmodel.work_orders import rows
from meridian.application.ports import (
    DocumentRow,
    RatificationRow,
    RunInProgress,
    RunRow,
    ThreadRow,
)
from meridian.application.sweep import DecisionSweep, SweepItem, is_deciding, sweep_items
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocumentType,
)

logger = logging.getLogger(__name__)

#: The PRD section whose text a describe run reads.
_PRD_CURRENT_STATE = "current-state"
#: The section that a design-details run needs an item of: the design phase writes it.
_FLOWS_SECTION = "key-flows"


@dataclass(frozen=True)
class PreparedResearch:
    """A started research run and its work, not yet scheduled (`DraftRunner.prepare_research`):
    the caller schedules `work`, alone or as the first step of a chain. `describe`: the Describe
    run of `sources` follows the research. `work` is None when the run ended at its start (no
    research possible, research.md §4.7): nothing follows it."""

    run: RunRow
    work: Coroutine[object, object, RunRow] | None
    describe: bool
    sources: list[str]


@dataclass(frozen=True)
class PreparedReview:
    """A started run of the owner's Review, not yet scheduled (`DraftRunner.prepare_review`):
    `kind` names what its work is (the builder pass, the consistency pass or the executor pass
    before the review, a plan's review before the review-fix loop, or a review alone), with the
    `sources` that it reads and, for a review alone, the builder run `built` that it sorts."""

    run: RunRow
    kind: Literal["builder", "consistency", "executor", "review-fix", "review"]
    sources: _Sources | None
    built: RunRow | None = None


@dataclass(frozen=True)
class ResearchPlan:
    """The research step that a check's verdicts (`rule_research`) or the owner's choice
    (`chosen_research`) gives (research-skip spec): the research run of `subjects` with
    `sources`, `skipped` and `by_owner` (`prepare_research`); with no subject, the skip is
    already recorded. `new_prd`: the first draft follows the research or the skip."""

    sources: list[str]
    subjects: list[str]
    skipped: dict[str, str]
    by_owner: list[str]
    new_prd: bool


def _design_refusal(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> str | None:
    """Why a design run is not available for `doc_type` with `structured` content, or None:
    its choice section needs exactly one chosen item and its Design Summary no item."""
    section = choice_section(doc_type)
    if section is None or section.choice is None:
        return "Only a document with a choice section can be designed"
    rule = section.choice
    chosen = [i for i in structured.get(section.id, ()) if i.get(rule.field) == rule.chosen]
    if len(chosen) != 1:
        return f"{section.title} has no {rule.chosen} item"
    if structured.get(SUMMARY_SECTION):
        return f"{doc_type.section(SUMMARY_SECTION).title} has an item; the design is drafted"
    return None


def _details_refusal(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> str | None:
    """Why a design-details run is not available, or None: the Design Summary and Key Flows
    need an item, no item of the settle section may be open, and a phase must be left
    (`details_phase`)."""
    if choice_section(doc_type) is None:
        return "Only a document with a choice section can have details"
    section = settle_section(doc_type)
    if section is None or section.settle is None:
        return "Only a document with a settle section can have details"
    if not structured.get(SUMMARY_SECTION):
        return f"{doc_type.section(SUMMARY_SECTION).title} has no item"
    rule = section.settle
    if any(i.get(rule.field) == rule.open for i in structured.get(section.id, ())):
        return f"{section.title} has an item that is {rule.open}"
    if not structured.get(_FLOWS_SECTION):
        return f"{doc_type.section(_FLOWS_SECTION).title} has no item"
    if details_phase(structured) is None:
        return f"{doc_type.section(DELTA_SECTION).title} has an item; the details are drafted"
    return None


def can_design(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> bool:
    """Whether the content `structured` of a `doc_type` document allows a design run:
    exactly one chosen option and no Design Summary item. The revision and the run lock are
    the caller's."""
    return _design_refusal(doc_type, structured) is None


def can_design_details(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> bool:
    """Whether the content `structured` allows a design-details run: a Design Summary and a
    Key Flows item, no `pending` decision, and a phase left (`details_phase`). The revision
    and the run lock are the caller's."""
    return _details_refusal(doc_type, structured) is None


def can_low_level_design(service: AuthoringService, doc_type: DocumentType) -> bool:
    """Whether a `doc_type` document allows a low-level-design run: the type designs one
    item of its parent (`AuthoringService.item_section`). The revision and the run lock are
    the caller's."""
    return service.item_section(doc_type) is not None


def can_plan(doc_type: DocumentType) -> bool:
    """Whether a `doc_type` document allows a plan run: the type has work orders or
    integration work orders. The revision, the empty Work Orders section, the start rule of an
    integration plan and the run lock are the caller's."""
    return (work_order_section(doc_type) or integration_work_order_section(doc_type)) is not None


def can_research(doc_type: DocumentType, state: str) -> bool:
    """Whether a `doc_type` document in `state` allows research, a run or a skip
    (research.md §4.3, `research_refusal`). The revision and the run lock are the caller's."""
    return research_refusal(doc_type, state) is None


def can_run_subjects(
    doc_type: DocumentType,
    sources: Sequence[str],
    binnacle: bool,
    subjects: Sequence[str] | None = None,
) -> tuple[list[str], dict[str, str]]:
    """The subjects of `doc_type`'s Research section that a research run with the chosen
    `sources` runs (research.md §4.3): `subjects` (None: each subject of the type), in the
    order of the declaration, less the ones that cannot run: `existing` with no source, and
    `decisions` with no source and no Binnacle (`binnacle`). Returns them and the subjects
    left out, each with its reason, for the record of the run (only when `subjects` is None).
    Raises `ValueError` for an unknown subject, and for a subject named in `subjects` that
    cannot run. The research run and the research-skip check both use it, so they agree."""
    section = doc_type.section(RESEARCH_SECTION)
    assert section.item is not None  # the declaration's research section holds claims
    known = next(f.values for f in section.item.fields if f.name == "subject")
    for subject in subjects or ():
        if subject not in known:
            raise ValueError(f"unknown subject {subject!r}; the subjects are {', '.join(known)}")
    left_out: dict[str, str] = {}
    if not sources:
        left_out["existing"] = "no source was chosen"
        if not binnacle:
            left_out["decisions"] = "no source was chosen, and Binnacle is not connected"
    for subject in subjects or ():  # a subject that the owner named must run
        if subject in left_out:
            raise ValueError(
                f"The subject {subject} needs a source"
                + (" or Binnacle" if subject == "decisions" else "")
            )
    asked = [s for s in known if (subjects is None or s in subjects) and s not in left_out]
    # the record of the run names a subject left out only when each subject was asked
    left_out = {s: why for s, why in left_out.items() if s in known and subjects is None}
    return asked, left_out


#: The reason of a research run in which no subject could run (research.md §4.7).
NO_RESEARCH = "No research was possible: web access is off and no source was chosen"


def research_waits(
    doc_type: DocumentType, stored: StoredContent | None, threads: Sequence[ThreadRow]
) -> str | None:
    """Why the options run of a `doc_type` document with the content `stored` waits for its
    research (research.md §4.5), or None: the Research section is empty (no research and no
    skip), or a blocking question on that section is open. None for a type that research
    does not take."""
    if not can_research(doc_type, "draft"):  # the type rule; a ratified one has no options open
        return None
    if stored is None or not stored.structured.get(RESEARCH_SECTION):
        return "Run the research or skip it first: the next step rests on its claims"
    header = stored.section_headers.get(RESEARCH_SECTION)
    n = sum(
        t.kind == "question" and t.state == "open" and t.severity == "blocking"
        and t.block_id == header
        for t in threads
    )  # fmt: skip
    if n:
        return (
            f"The research has {n} open blocking question{'s' if n > 1 else ''}: answer"
            f" {'them' if n > 1 else 'it'} first"
        )
    return None


def plan_waits(threads: Sequence[ThreadRow]) -> bool:
    """Whether a plan waits for its owner (plan-clarifications §5): a question item on it is
    open. The list "The agent's calls" is a question item, and Accept closes it."""
    return any(t.kind == "question" and t.state == "open" for t in threads)


#: The reason of the integration plan's start rule for each status of a component.
_NOT_READY = {
    "no-low-level": "no low-level TDD",
    "low-level-not-ratified": "no plan",
    "no-plan": "no plan",
    "plan-not-ratified": "the plan is not ratified",
}


def integration_not_ready(
    status: Mapping[str, str], names: Mapping[str, str]
) -> list[tuple[str, str, str]]:
    """The components that hold the integration plan's start, from `queue_preview`'s `status`
    and `names`: (id, name, reason), in the TDD's order."""
    return [(c, names.get(c) or c, _NOT_READY[s]) for c, s in status.items() if s != "queued"]


def _integration_input(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs],
    names: Mapping[str, str],
) -> tuple[str, str]:
    """The input of an integration plan run: the work orders that build each operation of a
    key flow of `tdd` (`operation_builders`, one line each), and for each component of
    `parts` (the latest ratified ones, in the TDD's order) its `proven_elsewhere` entries,
    its integration scenarios that have `needs` and its ratified plan's work orders (JSON)."""
    table = "\n".join(
        f"{op}: {', '.join(orders) or 'none'}"
        for op, orders in operation_builders(declaration, tdd, parts).items()
    )

    def items(
        content: Mapping[str, Sequence[object]] | None, section: str
    ) -> list[Mapping[str, object]]:
        return [i for i in (content or {}).get(section, ()) if isinstance(i, Mapping)]

    def keep(item: Mapping[str, object], *fields: str) -> dict[str, object]:
        return {f: item.get(f, []) for f in fields}

    orders = work_order_section(declaration.document_type("plan"))
    assert orders is not None  # a plan has work orders
    components = [
        {
            "component": part.component,
            "name": names.get(part.component, part.component),
            "proven_elsewhere": [
                keep(entry, "criterion", "reason")
                for summary in items(part.low_level, SUMMARY_SECTION)
                for entry in rows(summary, PROVEN_ELSEWHERE)
            ],
            "scenarios_with_needs": [
                keep(s, "id", "name", "needs")
                for s in items(part.low_level, SCENARIOS_SECTION)
                if s.get("needs")
            ],
            "work_orders": [
                keep(o, "id", "title", "goal", "builds", "depends_on")
                for o in items(part.plan, orders.id)
            ],
        }
        for part in parts
    ]
    return table or "none", _json(components)


#: The types whose review is followed by the review-fix loop (plan §5.5; owner ruling
#: 2026-12-01: the plan only for now; the integration plan as a plan, integration plan spec,
#: "The review"). A plan decides nothing, so an agent can fix each finding; a finding on a
#: design often needs the owner's decision first.
_FIX_LOOP_TYPES = frozenset({"plan", "integration-plan"})
#: The types that get the consistency pass before a later review (consistency-pass §4.1, §8):
#: the TDD too since trial 7, where its long tail of re-checks had no pass.
_CONSISTENCY_TYPES = frozenset({"tdd", "low-level-tdd"})


def consistency_due(
    runs: Sequence[RunRow],
    changed: frozenset[str],
    parent_changed: frozenset[str] = frozenset(),
) -> bool:
    """Whether a consistency pass runs before the next review (consistency-pass §4.1, §7.3):
    the document has a succeeded review, `changed` (the blocks changed since that review's base
    revision) or `parent_changed` (the parent's blocks changed since the document was last
    checked against it) is not empty, and no consistency run started since that review
    started."""
    latest = _latest_review(runs)
    return (
        latest is not None
        and bool(changed or parent_changed)
        and not any(r.verb == "consistency" and r.started_at > latest.started_at for r in runs)
    )


class DraftRunner:
    """Runs the PRD draft, revise, review, extract, detail, describe and options verbs through an
    `AgentEngine`; `sources` are the configured source repositories a describe run reads;
    `systems_text` gives the Systems list that each revise run on a TDD gets (MERIDIAN-144).

    Concurrency: one instance serves the whole process. The store's run lock, not this
    class, keeps one run per document; `start_prd_draft` schedules the work on the running
    event loop and holds each task until it ends.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        engine: AgentEngine,
        sources: Mapping[str, Path] | None = None,
        sweep: DecisionSweep | None = None,
        web_lookups: bool = False,
        source_refs: Mapping[str, str] | None = None,
        prompt_chars: int | None = DEFAULT_PROMPT_CHARS,
        read_chars: int | None = DEFAULT_READ_CHARS,
        consistency_pass: bool = True,
        limits: Mapping[str, Limits] | None = None,
        rating_pass: bool = False,
        explain_pass: bool = False,
        completeness_pass: bool = False,
        owner_brief_pass: bool = False,
        research_skip: str = "ask",
        systems_text: Callable[[], Awaitable[str]] | None = None,
    ) -> None:
        self._limits = limits or {}
        self._read_chars = read_chars
        self._source_refs = dict(source_refs or {})  # name -> branch; default "main"
        self._web_lookups = web_lookups
        self._research_skip = research_skip
        self._consistency_pass = consistency_pass
        self._sweep = sweep
        self._service = service
        service.use_actions(is_run)
        self._sources = dict(sources or {})
        self._engine = engine
        self._declaration = declaration
        self._builder = _built(
            lambda: _Verb(
                builder_system(),
                builder_schema(),
                builder_retry_prompt,
                repair_prompt,  # never sent: a builder output has no check
            )
        )
        self._passes = _Passes(service, declaration, engine, prompt_chars, read_chars, self._limits)
        self._sessions = _Sessions(
            service, declaration, engine, self._limits, prompt_chars, web_lookups
        )
        self._review_runs = _ReviewRuns(
            service,
            declaration,
            self._sessions,
            self._passes,
            sweep,
            self._limits,
            rating_pass=rating_pass,
            explain_pass=explain_pass,
            completeness_pass=completeness_pass,
            owner_brief_pass=owner_brief_pass,
        )
        self._revise_runs = _ReviseRuns(
            service,
            declaration,
            self._sessions,
            self._passes,
            sweep,
            self._limits,
            prompt_chars,
            explain_pass,
            systems_text,
        )
        self._consistency_runs = _ConsistencyRuns(service, declaration, self._sessions)
        self._short_runs = _ShortRuns(service, declaration, self._sessions, sweep)
        self._research_runs = _ResearchRuns(
            service, declaration, engine, self._sessions, sweep, self._limits, read_chars
        )
        self._research_checks = _ResearchChecks(
            service, declaration, engine, self._sessions, self._limits, read_chars
        )
        self._system_review_runs = _SystemReviewRuns(
            service, declaration, self._sessions, self._limits, prompt_chars, read_chars
        )
        # The work of each verb, under the names that the API, the tests and the evals call.
        self.run_review = self._review_runs.run_review
        self.run_revise = self._revise_runs.run_revise
        self.run_consistency = self._consistency_runs.run_consistency
        self.run_prd_draft = self._short_runs.run_prd_draft
        self.run_extract = self._short_runs.run_extract
        self.run_decisions = self._short_runs.run_decisions
        self.run_lookup = self._short_runs.run_lookup
        self.run_research = self._research_runs.run_research
        self.run_research_check = self._research_checks.run_research_check
        self._tasks: set[asyncio.Task[RunRow]] = set()

    @property
    def service(self) -> AuthoringService:
        """The authoring service that the runs use."""
        return self._service

    @property
    def source_names(self) -> list[str]:
        """The names of the configured source repositories, sorted."""
        return sorted(self._sources)

    @property
    def research_skip(self) -> str:
        """The research step's mode: `ask`, `rule` or `assisted` (research-skip spec)."""
        return self._research_skip

    async def start_prd_draft(self, document_id: UUID) -> RunRow:
        """Start a first-draft run in the background and return its `running` row.

        Raises `ValueError` when the document already has a revision with content outside its
        Research section, or a suggestion waits (a draft is only ever the first content), or
        the draft waits for its research (`research_waits`), `RunInProgress` when another run
        works on the document, and `DocumentNotFound`. Nothing is started when it raises.
        When the owner skipped the research of the PRD before any revision (`creation_skip`),
        the research does not hold the draft: the draft carries the skip (research.md §4.7).
        """
        open_prompt_record()
        view = await self._service.document_view(document_id)
        stored = (
            None
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content)
        )
        if stored is not None and not only_research(stored):
            raise ValueError("the document has a revision; a first draft is not possible")
        if view.live_proposal is not None:
            raise ValueError("a suggestion waits for a decision; decide it first")
        doc_type = self._declaration.document_type(view.document.doc_type)
        threads = await self._service.threads(document_id)
        # the lock first: while the research runs, the answer is 409, not "run the research"
        if running := [r for r in await self._service.runs_for(document_id) if r.ended_at is None]:
            raise RunInProgress(f"run {running[0].id} is working on document {document_id}")
        research_skip = (
            None if stored is not None else await self._service.creation_skip(document_id)
        )
        if research_skip is None and (waits := research_waits(doc_type, stored, threads)):
            raise ValueError(waits)
        run = await self._service.start_run(document_id, "draft", None)
        self._schedule(self.run_prd_draft(run, research_skip))
        return run

    async def start_revise(self, document_id: UUID, note: str) -> RunRow:
        """Start a revise run in the background and return its `running` row; the agent
        reads the latest revision. Raises `ValueError` when the document has no revision
        or the note is blank, `RunInProgress` and `DocumentNotFound`. Nothing is started
        when it raises."""
        open_prompt_record()
        return await self._start_revise(document_id, note, "revise")

    async def start_details(self, document_id: UUID, feature_id: str) -> RunRow:
        """Start a revise run of verb `detail` that drafts the requirements, acceptance
        criteria and NFRs of feature `feature_id` (journey §6). Raises `ValueError` when
        no item of the document's features section has that id, else as `start_revise`."""
        open_prompt_record()
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        stored = (
            {}
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content).structured
        )
        if not any(
            item.get("id") == feature_id
            for section_id in detail_sections(doc_type)
            for item in stored.get(section_id, ())
        ):
            raise ValueError(f"{feature_id} is not a feature of this document")
        return await self._start_revise(document_id, details_note(feature_id), "detail")

    async def start_describe(self, document_id: UUID, sources: Sequence[str]) -> RunRow:
        """Start a revise run of verb `describe` that reads the chosen `sources` (names)
        and suggests the document's Current Architecture entries (high-level TDD §2). Each
        source's commit is recorded first. Raises `ValueError` (no source, an unknown
        source, a source with no origin commit, a type without the section), else as
        `start_revise`."""
        run, work = await self._prepare_describe(document_id, sources)
        self._schedule(work)
        return run

    async def _prepare_describe(
        self, document_id: UUID, sources: Sequence[str]
    ) -> tuple[RunRow, Coroutine[object, object, RunRow]]:
        """`start_describe`, with the run's work not yet scheduled."""
        open_prompt_record()
        if not sources:
            raise ValueError("Choose at least one source")
        for name in sources:
            if name not in self._sources:
                raise ValueError(f"unknown source {name!r}")
        doc = (await self._service.document_view(document_id)).document
        doc_type = self._declaration.document_type(doc.doc_type)
        if all(section.id != DESCRIBE_SECTION for section in doc_type.sections):
            raise ValueError("Only a document with a Current Architecture section can be described")
        reads = await self._read_sources(sorted(set(sources)), "describe")
        if len(reads.sources) < len(set(sources)):
            missing = min(set(sources) - set(reads.sources))
            ref = self._source_refs.get(missing, "main")
            raise ValueError(  # no path out
                f"source {missing!r} has no origin remote or no origin/{ref}"
            )
        chosen = _Sources(reads, items=await self._item_reads(document_id, reads.budget))
        # The PRD is the parent's parent: what the parent reads of its own parent.
        prd = None if doc.parent_id is None else await self._service.parent_content(doc.parent_id)
        current = "\n\n".join(
            block.markdown for block in (prd.narrative if prd else {}).get(_PRD_CURRENT_STATE, ())
        )
        note = describe_note(
            source_lines(reads),
            current or "none",
            _today(),
        )
        return await self._prepare_revise(document_id, note, "describe", chosen)

    async def start_research(
        self,
        document_id: UUID,
        sources: Sequence[str],
        subjects: Sequence[str] | None = None,
        *,
        skipped: Mapping[str, str] | None = None,
        by_owner: Collection[str] = (),
    ) -> RunRow:
        """Start a research run in the background and return its `running` row, as
        `prepare_research`; no step follows it (the coordinator's `start_research` chains
        Describe or the draft). Raises as `prepare_research`."""
        prepared = await self.prepare_research(
            document_id, sources, subjects, skipped=skipped, by_owner=by_owner
        )
        if prepared.work is not None:
            self._schedule(prepared.work)
        return prepared.run

    async def prepare_research(
        self,
        document_id: UUID,
        sources: Sequence[str],
        subjects: Sequence[str] | None = None,
        *,
        skipped: Mapping[str, str] | None = None,
        by_owner: Collection[str] = (),
    ) -> PreparedResearch:
        """Start a research run and return it with its work, not yet scheduled
        (docs/components/research.md §4.3): one session for each subject, and code stores the
        checked claims in the Research section. `sources` are the names of the sources that
        the sessions read (none: no source tools); `subjects` are the subjects to research
        (None: each subject of the type); each subject of `skipped` gets one `skipped` claim
        with its reason, in the same revision as the claims (research-skip spec; a subject
        both asked and skipped, or a skip with no research session, is a `ValueError`; each
        reason is checked before the run, `skip_reasons`): "Skipped by the owner" for the
        subjects of `by_owner` (the owner's own choice), else "Skipped by the rule". The subject
        `existing` of a type with a Current Architecture section is the Describe run, which
        follows the research run (`describe`); with no other subject, the result is the Describe
        run and its work (`describe` False). The subject `decisions` needs a source or
        Binnacle. Raises `ValueError` (a type with no Research section, no revision, an
        unknown source or subject, a subject asked by name that cannot run), `RunInProgress`
        and `DocumentNotFound`. Nothing is started when it raises."""
        open_prompt_record()
        for name in sources:
            if name not in self._sources:
                raise ValueError(f"unknown source {name!r}")
        if subjects is not None and not subjects:
            raise ValueError("Choose at least one subject")
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        if refusal := research_refusal(doc_type, view.document.state):
            raise ValueError(refusal)
        asked, left_out = can_run_subjects(doc_type, sources, self._sweep is not None, subjects)
        if skipped:
            every, absent = can_run_subjects(doc_type, sources, self._sweep is not None)
            if unknown := sorted(set(skipped) - set(every) - set(absent)):
                raise ValueError(f"unknown subject {unknown[0]!r}")
            if both := sorted(set(skipped) & set(asked)):
                raise ValueError(f"The subject {both[0]} is both asked and skipped")
            skipped = await self._service.skip_reasons(document_id, skipped, by_owner)
        # the subject `existing` of a type with Current Architecture is Describe (§4.3); of a
        # PRD it is a local research session
        describe = "existing" in asked and _has_describe_section(doc_type)
        research = [s for s in asked if not (describe and s == "existing")]
        if not research:
            if skipped:
                raise ValueError("A skip needs a research session; Describe stores no claim")
            run, work = await self._prepare_describe(document_id, sources)
            return PreparedResearch(run, work, False, list(sources))
        base = None if view.latest_revision is None else view.latest_revision.id
        if LOCAL_SUBJECTS.isdisjoint(research) and self._sessions.open_web(RESEARCH_VERB) is None:
            # research.md §4.7: no subject can find a fact, so no session starts; the run says
            # why, and the next step waits for the owner's skip
            run = await self._service.start_run(document_id, RESEARCH_VERB, base)
            failed = await self._service.fail_run(run.id, NO_RESEARCH, 1, None)
            return PreparedResearch(failed, None, False, list(sources))
        reads = await self._chosen_reads(sources, RESEARCH_VERB)
        run = await self._service.start_run(document_id, RESEARCH_VERB, base)
        work = self.run_research(run, research, reads, left_out, skipped, by_owner)
        return PreparedResearch(run, work, describe, list(sources))

    async def _chosen_reads(self, sources: Sequence[str], verb: str) -> SourceReads | None:
        """The chosen `sources` at their commits for a `verb` run (None: no source). Raises
        `ValueError` for a source with no origin commit."""
        if not sources:
            return None
        reads = await self._read_sources(sorted(set(sources)), verb)
        if len(reads.sources) < len(set(sources)):
            missing = min(set(sources) - set(reads.sources))
            ref = self._source_refs.get(missing, "main")
            raise ValueError(f"source {missing!r} has no origin remote or no origin/{ref}")
        return reads

    async def start_research_check(self, document_id: UUID, sources: Sequence[str]) -> RunRow:
        """Start a research-skip check run in the background, as `prepare_research_check`, and
        return its `running` row; no step follows it (the coordinator's `rule` chain does)."""
        run, work = await self.prepare_research_check(document_id, sources)
        self._schedule(work)
        return run

    async def prepare_research_check(
        self, document_id: UUID, sources: Sequence[str]
    ) -> tuple[RunRow, Coroutine[object, object, RunRow]]:
        """Start a research-skip check run and return it with its work, not yet scheduled
        (research.md §4.5, the rule): for each subject that a research run with `sources` runs
        (`can_run_subjects`) and that code does not always run (`LOCAL_SUBJECTS`), the agent
        gives `research` or `skip` with one sentence of reason. It reads what the research
        reads, can search `sources`, and has no web. Raises as `prepare_research`. Nothing is
        started when it raises."""
        open_prompt_record()
        for name in sources:
            if name not in self._sources:
                raise ValueError(f"unknown source {name!r}")
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        if refusal := research_refusal(doc_type, view.document.state):
            raise ValueError(refusal)
        asked, _ = can_run_subjects(doc_type, sources, self._sweep is not None)
        judged = [s for s in asked if s not in LOCAL_SUBJECTS]
        always = [s for s in asked if s in LOCAL_SUBJECTS]
        reads = await self._chosen_reads(sources, RESEARCH_SKIP_VERB)
        base = None if view.latest_revision is None else view.latest_revision.id
        run = await self._service.start_run(document_id, RESEARCH_SKIP_VERB, base)
        return run, self.run_research_check(run, judged, reads, sources, always)

    async def prepare_research_step(
        self, document_id: UUID
    ) -> tuple[RunRow, Coroutine[object, object, RunRow]] | None:
        """The research step of a new TDD in the `rule` and `assisted` modes (research-skip
        spec): the check run with every configured source and its work, not yet scheduled
        (`prepare_research_check`). None in the `ask` mode (the owner starts the research), for
        a type that takes no research, and when the check cannot start (logged): the `ask`
        actions stay, as after a failed check."""
        if self._research_skip == "ask":
            return None
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        if research_refusal(doc_type, view.document.state):  # the normal case of a low-level TDD
            return None
        try:
            return await self.prepare_research_check(document_id, self.source_names)
        except ValueError as exc:  # a config error, as a source with no origin remote
            logger.warning("document %s: no research check: %s", document_id, exc)
            return None

    async def chosen_research(
        self,
        document_id: UUID,
        subjects: Sequence[str],
        sources: Sequence[str],
        reason: str | None,
        actor: Actor,
    ) -> ResearchPlan:
        """The research step of the owner's choice after the check in the `assisted` mode
        (research-skip spec): the research of `subjects` and the subjects code always runs,
        with `sources`; each other subject of the check gets a `skipped` claim, with the agent's
        reason when the agent said skip, else with the owner's `reason` (needed). With no
        subject to run, or none that can find a fact (`NO_RESEARCH`), a skip, recorded here:
        the owner's (`skip_research` with `reason`) when the owner skips a subject the agent
        said to research, else the rule's (`skip_by_rule`: the agent's reasons, and why the
        other subjects cannot run). Raises `ValueError` (no check waits: the research step is
        done, or the check has no verdicts; an unknown source or subject; a subject that cannot
        run; a reason needed); nothing is recorded then."""
        check = await self._service.research_check(document_id)
        if check is None or not check.verdicts:
            raise ValueError(
                "No research check waits for a choice: the research step is done, or the"
                " check has no verdicts"
            )
        for name in sources:
            if name not in self._sources:
                raise ValueError(f"unknown source {name!r}")
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        binnacle = self._sweep is not None
        if subjects:  # an unknown subject; a subject that cannot run with these sources
            can_run_subjects(doc_type, sources, binnacle, subjects)
        every, left_out = can_run_subjects(doc_type, sources, binnacle)
        run = [s for s in every if s in subjects or s in LOCAL_SUBJECTS]
        left = [v for v in check.verdicts if v["subject"] not in subjects]
        by_owner = [v["subject"] for v in left if v["verdict"] != "skip"]
        if by_owner and not (reason or "").strip():
            raise ValueError(
                f"Skipping {', '.join(by_owner)}, which the agent said to research, needs"
                " your reason"
            )
        new_prd = view.latest_revision is None
        if not run or (
            LOCAL_SUBJECTS.isdisjoint(run) and self._sessions.open_web(RESEARCH_VERB) is None
        ):
            if by_owner:  # the owner skips against the agent's advice: the owner's skip
                await self._service.skip_research(document_id, reason or "", actor)
            else:  # the owner keeps the agent's skips: the rule's skip, as in `rule_research`
                agent = {v["subject"]: v["reason"] for v in left}
                reasons = dict.fromkeys(run, NO_RESEARCH) | agent | left_out
                await self._service.skip_by_rule(document_id, reasons)
            return ResearchPlan(list(sources), [], {}, [], new_prd)
        skipped = {
            v["subject"]: (reason or "") if v["subject"] in by_owner else v["reason"] for v in left
        }
        return ResearchPlan(list(sources), run, skipped, by_owner, new_prd)

    async def rule_research(self, check: RunRow) -> ResearchPlan:
        """The `rule` mode's research step after the succeeded check run `check` (research-skip
        spec): the research of the `research` verdicts and the subjects code always runs, with
        the `skip` verdicts as its skipped subjects; when no subject can find a fact, the rule's
        skip of each subject (`skip_by_rule`), recorded here."""
        record = (check.usage or {})["research_skip"]
        assert isinstance(record, dict)  # the check's record (`run_research_check`)
        verdicts: list[dict[str, str]] = record["verdicts"]
        sources = sorted(set(record["sources"]))
        view = await self._service.document_view(check.document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        asked, left_out = can_run_subjects(doc_type, sources, self._sweep is not None)
        wanted = {v["subject"] for v in verdicts if v["verdict"] == "research"}
        research = [s for s in asked if s in LOCAL_SUBJECTS or s in wanted]
        skipped = {v["subject"]: v["reason"] for v in verdicts if v["verdict"] == "skip"}
        new_prd = view.latest_revision is None
        if research and not (
            LOCAL_SUBJECTS.isdisjoint(research) and self._sessions.open_web(RESEARCH_VERB) is None
        ):
            return ResearchPlan(sources, research, skipped, [], new_prd)
        # no subject can find a fact (research.md §4.7): the rule skips each subject
        reasons = dict.fromkeys(research, NO_RESEARCH) | skipped | left_out
        await self._service.skip_by_rule(check.document_id, reasons)
        return ResearchPlan(sources, [], {}, [], new_prd)

    async def start_options(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `options` that suggests the candidates of the
        document's choice section (high-level TDD §3); the PRD, the document's grandparent,
        comes with the parent in its prompt. Raises `ValueError` when the type has no choice section
        or that section has a chosen item, else as `start_revise`."""
        open_prompt_record()
        view = await self._service.document_view(document_id)
        section = choice_section(self._declaration.document_type(view.document.doc_type))
        if section is None or section.choice is None:
            raise ValueError("Only a document with a choice section can have options")
        rule = section.choice
        stored = (
            {}
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content).structured
        )
        if any(item.get(rule.field) == rule.chosen for item in stored.get(section.id, ())):
            raise ValueError(f"{section.title} has a {rule.chosen} item; options are closed")
        content = (
            None
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content)
        )
        doc_type = self._declaration.document_type(view.document.doc_type)
        if waits := research_waits(doc_type, content, await self._service.threads(document_id)):
            raise ValueError(waits)
        return await self._start_revise(document_id, options_note(), "options")

    async def start_design(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `design` (high-level TDD §4). Raises `ValueError` with
        the reason when the document has no one chosen option or has a Design Summary item,
        else as `start_revise`."""
        open_prompt_record()
        return await self._start_verb(document_id, _design_refusal, design_note(), "design")

    async def start_design_details(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `design-details` (high-level TDD §4). Raises
        `ValueError` with the reason when the document has no Design Summary item or has an
        pending decision, else as `start_revise`."""
        open_prompt_record()
        return await self._start_verb(
            document_id, _details_refusal, design_details_note(), "design-details"
        )

    async def start_low_level_design(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `low-level-design`, a decide-first round (low-level
        TDD §3, slice 3 §1). Raises `ValueError` when the document's type does not design one
        item of its parent or its Integration Scenarios has an item, else as `start_revise`."""
        open_prompt_record()

        def refusal(
            doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
        ) -> str | None:
            if not can_low_level_design(self._service, doc_type):
                return "Only a document that designs one item of its parent can draft this design"
            if structured.get(SCENARIOS_SECTION):
                title = doc_type.section(SCENARIOS_SECTION).title
                return f"{title} has an item; the design is drafted"
            return None

        return await self._start_verb(
            document_id, refusal, low_level_design_note(), "low-level-design"
        )

    async def start_plan(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `plan` (plan §4): it writes the whole plan as one
        suggestion. Raises `ValueError` when the document's type has no work orders or its
        Work Orders section has an item, or while a question on the plan is open
        (`plan_waits`) or a suggestion of it waits on the owner, else as `start_revise`. On
        an integration plan (integration plan spec, "The run") the note is `integration-plan.md` with its input, the start rule
        (`integration_refusal`) refuses, and no question holds the run."""
        open_prompt_record()
        return await self._start_plan(document_id)

    async def start_integration_plan(self, tdd_id: UUID, operator: Actor) -> RunRow:
        """Start the TDD's integration plan if it has none (`start_child`, by `operator`),
        then its plan run (`start_plan`). Raises `ValueError` with the start rule's text
        (`integration_refusal`), else as `start_child` and `start_plan`."""
        open_prompt_record()
        if reason := await self.integration_refusal(tdd_id):
            raise ValueError(reason)
        plan = await self._service.integration_plan_of(tdd_id) or await self._service.start_child(
            tdd_id, operator, child_type="integration-plan"
        )
        return await self._start_plan(plan.id)

    async def _start_plan(self, document_id: UUID) -> RunRow:
        """`start_plan`, in the prompt record that the caller opened."""

        def refusal(
            doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
        ) -> str | None:
            section = work_order_section(doc_type) or integration_work_order_section(doc_type)
            if section is None:
                return "Only a plan can be planned"
            if structured.get(section.id):
                return f"{section.title} has an item; the plan is drafted"
            # after the drafted check: on a drafted plan, accepting its suggestion would not help
            return waiting

        waiting: str | None = None
        doc = (await self._service.document_view(document_id)).document
        doc_type = self._declaration.document_type(doc.doc_type)
        if work_order_section(doc_type) is not None:
            if plan_waits(await self._service.threads(document_id)):
                raise ValueError(
                    "The plan has open questions: answer and accept each one, and accept the"
                    " list of the agent's calls"
                )
            waiting = await self._suggestion_waits(document_id, "The plan")
        checks = "\n".join(f"- {line}" for line in describe_checks(self._declaration, doc.doc_type))
        items = await self._sessions.routed_items(document_id)
        if integration_work_order_section(doc_type) is None or doc.parent_id is None:
            note = plan_note(checks, items)
        else:
            if reason := await self.integration_refusal(doc.parent_id):
                raise ValueError(reason)
            assert doc_type.parent is not None  # an integration plan's parent is its TDD
            tdd = (await self._service.ancestors(document_id))[doc_type.parent].structured
            parts, names = await self._service.ratified_parts(doc.parent_id)
            note = integration_plan_note(
                checks, *_integration_input(self._declaration, tdd, parts, names), items
            )
        return await self._start_verb(document_id, refusal, note, "plan")

    async def integration_refusal(
        self, tdd_id: UUID, not_ready: Sequence[tuple[str, str, str]] | None = None
    ) -> str | None:
        """Why the TDD's integration plan cannot be written now, or None (the one start
        rule): the TDD's latest revision is ratified and its decisions are recorded
        (`start_child`'s rule), each component of it has a plan whose latest revision is
        ratified (the status of the work queue's sources, `queue_preview`), and no suggestion
        of the integration plan waits on the owner (a run stores the plan as a suggestion).
        A caller that has `integration_not_ready` of the TDD passes it as `not_ready`."""
        if reason := await self._parts_refusal(tdd_id, not_ready):
            return reason
        plan = await self._service.integration_plan_of(tdd_id)
        return (
            None if plan is None else await self._suggestion_waits(plan.id, "The integration plan")
        )

    async def _suggestion_waits(self, plan_id: UUID, name: str) -> str | None:
        """Why the plan `name` cannot start a run, or None: a suggestion of it waits on the
        owner (a run stores the plan as a suggestion, so its work orders are still empty)."""
        if any(s.row.state == "waiting" for s in await self._service.suggestions(plan_id)):
            return f"{name} has a suggestion that waits on you: accept or reject it first"
        return None

    async def _parts_refusal(
        self, tdd_id: UUID, not_ready: Sequence[tuple[str, str, str]] | None = None
    ) -> str | None:
        """The parts of `integration_refusal` before the plan: the TDD's latest revision is
        ratified, its decisions are recorded, and each component has a ratified plan."""
        if not await self._service.latest_ratified(tdd_id):
            return "Start the integration plan needs the TDD's latest revision ratified"
        if (unfinished := await self._service.decisions_notice(tdd_id)) is not None:
            return unfinished
        if not_ready is None:
            not_ready = integration_not_ready(*await self._service.queue_preview(tdd_id))
        if not_ready:
            return (
                "The integration plan needs a ratified plan of each component. Not ready: "
                + "; ".join(f"{name}: {reason}" for _, name, reason in not_ready)
            )
        return None

    async def system_review_refusal(self, tdd_id: UUID) -> str | None:
        """Why the TDD's review of all plans cannot start now, or None (MERIDIAN-132, "The
        start rule"), the first reason that holds: the parts of `integration_refusal` before
        the plan; a low-level TDD with a draft after its ratification; no integration plan,
        or none with a work order; a suggestion of it that waits; a run on a document under
        the TDD; a review of all plans that is current."""
        return await self._parts_refusal(tdd_id) or await self._system_review_runs.refusal(tdd_id)

    async def system_review_counts(self, tdd_id: UUID) -> tuple[int, int]:
        """The dependencies and the system scenarios that a review of all plans would read now."""
        return await self._system_review_runs.counts(tdd_id)

    async def start_system_review(self, tdd_id: UUID) -> RunRow:
        """Start the review of all plans of the TDD on its integration plan in the background
        and return its `running` row. Raises `ValueError` with the start rule's reason
        (`system_review_refusal`) or a cycle of the work orders' needs, and `RunInProgress`.
        Nothing is started when it raises."""
        open_prompt_record()
        if reason := await self.system_review_refusal(tdd_id):
            raise ValueError(reason)
        run, work = await self._system_review_runs.prepare(tdd_id)
        self._schedule(work)
        return run

    async def _start_verb(
        self,
        document_id: UUID,
        refusal: Callable[[DocumentType, Mapping[str, Sequence[Mapping[str, object]]]], str | None],
        note: str,
        verb: str,
    ) -> RunRow:
        """Start the `verb` run unless `refusal` gives a reason for the latest revision."""
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        stored = (
            {}
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content).structured
        )
        if reason := refusal(doc_type, stored):
            raise ValueError(reason)
        return await self._start_revise(document_id, note, verb)

    async def _start_revise(
        self,
        document_id: UUID,
        note: str,
        verb: str,
        sources: _Sources | None = None,
        item_id: UUID | None = None,
        *,
        fix: frozenset[str] | None = None,
        pass_run: UUID | None = None,
    ) -> RunRow:
        """`start_revise`, recording the run with `verb`; a describe or fix run gives its
        `sources`, any other run reads `_sources_for` the document. An answer run names its item
        `item_id`; on a document outside the `design` stream it gets its own `read_items`. A
        fix run (`start_fix`) gives its blocks `fix` and its consistency run `pass_run`."""
        run, work = await self._prepare_revise(
            document_id, note, verb, sources, item_id, fix=fix, pass_run=pass_run
        )
        self._schedule(work)
        return run

    async def _prepare_revise(
        self,
        document_id: UUID,
        note: str,
        verb: str,
        sources: _Sources | None = None,
        item_id: UUID | None = None,
        *,
        fix: frozenset[str] | None = None,
        pass_run: UUID | None = None,
    ) -> tuple[RunRow, Coroutine[object, object, RunRow]]:
        """`_start_revise`, with the run's work not yet scheduled."""
        if not note.strip():
            raise ValueError("a revise needs a note")
        latest = (await self._service.document_view(document_id)).latest_revision
        if latest is None:
            raise ValueError("the document has no revision; draft it first")
        if sources is None:
            sources = await self._sources_for(document_id, verb)
        items = None
        if item_id is not None and sources is None:
            items = await self._item_reads(
                document_id,
                ReadBudget(size_for(self._limits, verb, "read_chars", self._read_chars)),
            )
        run = await self._service.start_run(document_id, verb, latest.id, item_id)
        return run, self.run_revise(run, note, sources, items, fix=fix, pass_run=pass_run)

    async def _to_record(self, document_id: UUID) -> tuple[RatificationRow, list[SweepItem]] | None:
        """The latest ratification and the items of it that Binnacle does not hold yet;
        None for a document that is not of a deciding type, has no ratification, or has
        nothing left to record (or when there is no sweep)."""
        if self._sweep is None:
            return None
        doc = (await self._service.document_view(document_id)).document
        doc_type = self._declaration.document_type(doc.doc_type)
        if not is_deciding(doc_type):
            return None
        ratification = await self._service.latest_ratification(document_id)
        if ratification is None:
            return None
        stored = await self._service.stored_revision(ratification.revision_id)
        items = await self._sweep.pending(document_id, sweep_items(doc_type, stored.structured))
        return (ratification, items) if items else None

    async def decisions_left(self, document_id: UUID) -> bool:
        """Whether the decision sweep has items of the document left to record (False with no
        sweep): the service's decisions check, which the coordinator wires."""
        return await self._to_record(document_id) is not None

    async def can_record_decisions(self, document_id: UUID) -> bool:
        """Whether `start_decisions` would start a run: a deciding type with a
        ratification, no run working on it and an item not yet in Binnacle."""
        if await self._to_record(document_id) is None:
            return False
        return all(r.state != "running" for r in await self._service.runs_for(document_id))

    async def start_decisions(self, document_id: UUID) -> RunRow | None:
        """Start a decisions run on the document's latest ratification in the background
        and return its `running` row; None when the type is not deciding or nothing is left
        to record. Raises `ValueError("The document is not ratified")`, `RunInProgress`
        and `DocumentNotFound`."""
        open_prompt_record()
        doc = (await self._service.document_view(document_id)).document
        if not is_deciding(self._declaration.document_type(doc.doc_type)):
            return None
        if await self._service.latest_ratification(document_id) is None:
            raise ValueError("The document is not ratified")
        found = await self._to_record(document_id)
        if found is None:
            return None
        ratification, items = found
        sources = await self._sources_for(document_id, "decisions")
        run = await self._service.start_run(document_id, "decisions", ratification.revision_id)
        self._schedule(self.run_decisions(run, items, sources))
        return run

    async def _read_sources(self, names: Sequence[str], verb: str) -> SourceReads:
        """The sources `names` at `origin/<ref>` (default `main`), recorded now; a source with
        no `origin` or no `origin/<ref>` is left out."""
        commits, remotes, stale = {}, {}, []
        for name in names:
            path = self._sources[name]
            try:
                remote, commit, fetched = await remote_commit(
                    path, self._source_refs.get(name, "main")
                )
            except ValueError:
                continue
            commits[name], remotes[name] = (path, commit), remote
            if not fetched:
                stale.append(name)
        return SourceReads(
            commits,
            remotes,
            stale,
            read_chars=size_for(self._limits, verb, "read_chars", self._read_chars),
        )

    async def _sources_for(self, document_id: UUID, verb: str) -> _Sources | None:
        """Every configured source at its commit, recorded now, for a document of the
        `design` stream (a source with no origin commit is skipped and named in the prompt);
        None for any other document (a PRD or an FRD reads no source)."""
        doc = (await self._service.document_view(document_id)).document
        if doc.stream != "design":
            return None
        reads = await self._read_sources(sorted(self._sources), verb)
        return _Sources(
            reads if reads.sources else None,
            tuple(name for name in sorted(self._sources) if name not in reads.sources),
            _has_describe_section(self._declaration.document_type(doc.doc_type)),
            await self._item_reads(document_id, reads.budget),
        )

    async def _item_reads(self, document_id: UUID, budget: ReadBudget) -> ItemReads | None:
        """`read_items` over the latest revision and the ancestors, and for a low-level TDD
        each ratified sibling (MERIDIAN-107: a caller names the builder's details by
        reference, and reads them); None before a revision."""
        view = await self._service.document_view(document_id)
        if view.latest_revision is None:
            return None
        siblings: list[tuple[str, StoredContent]] = []
        doc = view.document
        if doc.doc_type == "low-level-tdd" and doc.parent_id is not None:
            for child in await self._service.children_of(doc.parent_id):
                if child.id == doc.id or child.doc_type != "low-level-tdd":
                    continue
                if child.state != "ratified":  # a draft sibling still changes
                    continue
                other = await self._service.document_view(child.id)
                if other.latest_revision is not None:
                    content = StoredContent.model_validate(other.latest_revision.content)
                    siblings.append((other.document.title, content))
        return ItemReads(
            self._declaration,
            view.document.title,
            StoredContent.model_validate(view.latest_revision.content),
            await self._service.ancestors(document_id),
            budget,
            siblings,
        )

    async def start_extract(self, prd_id: UUID, operator: Actor) -> RunRow:
        """Start an extract run on PRD `prd_id` in the background and return its `running`
        row (journey §6; DEC-0021); `operator` pressed Extract and saves the FRD's first
        revision. Raises `ValueError` when the PRD's latest revision is not ratified or
        the PRD has an FRD, `RunInProgress` and `DocumentNotFound`. Nothing is started
        when it raises."""
        open_prompt_record()
        base = await self._service.extract_base(prd_id)
        if await self._service.children_of(prd_id):
            raise ValueError("This PRD already has an FRD")
        run = await self._service.start_run(prd_id, "extract", base.id)
        self._schedule(self.run_extract(run, operator))
        return run

    async def start_answer(self, item_id: UUID) -> RunRow:
        """Start a revise run that turns the owner's answer in item `item_id`'s replies
        into a suggestion, as `start_revise` does. Raises as `start_revise` does,
        `ThreadNotFound`, and `ValueError` when no human wrote on the item: the run puts the
        owner's answer into the document, so with none it could only change nothing
        (MERIDIAN-99)."""
        open_prompt_record()
        thread = await self._service.thread(item_id)
        if not any(
            m.thread_id == thread.id and m.author.startswith("human:")
            for m in await self._service.thread_messages(thread.document_id)
        ):
            raise ValueError("the item has no owner reply: reply first, then ask for a suggestion")
        return await self._start_revise(
            thread.document_id, answer_note(str(item_id)), "revise", item_id=thread.id
        )

    async def prepare_review(self, document_id: UUID) -> PreparedReview:
        """Start a run of the latest revision and return it with what its work needs, not yet
        scheduled (a review, builder or consistency run; journey §3: the operator's Review
        writes a request first); the coordinator's `start_review` schedules it. Raises
        `ValueError` when no review request is open, `RunInProgress` and `DocumentNotFound`.
        Nothing is started when it raises."""
        open_prompt_record()
        if all(
            r.completed_at is not None for r in await self._service.review_requests(document_id)
        ):
            raise ValueError("no review request is open; request a review first")
        view = await self._service.document_view(document_id)
        latest = view.latest_revision
        assert latest is not None  # a review request names a revision
        sources = await self._sources_for(document_id, "review")
        built: RunRow | None = None
        runs = await self._service.runs_for(document_id)  # newest first
        # R6: the builder pass, low-level only: the first review of a low-level TDD
        if view.document.doc_type == "low-level-tdd" and _latest_full(runs) is None:
            # A builder run on this revision (its review failed) is used again.
            built = next(
                (
                    r
                    for r in runs
                    if r.verb == "builder"
                    and r.state == "succeeded"
                    and r.base_revision_id == latest.id
                ),
                None,
            )
            if built is None:
                run = await self._service.start_run(document_id, "builder", latest.id)
                # the first review of a low-level TDD: the builder pass (§5)
                return PreparedReview(run, "builder", sources)
        if view.document.doc_type in _CONSISTENCY_TYPES:
            since = _latest_review(runs)
            if (
                self._consistency_pass
                and since is not None
                and since.base_revision_id is not None
                and consistency_due(
                    runs,
                    await self._service.changed_since(document_id, since.base_revision_id),
                    (await self._consistency_runs.parent_changes(document_id, runs))[2],
                )
            ):
                run = await self._service.start_run(document_id, "consistency", latest.id)
                # a later review: the consistency pass first (consistency-pass §4.1)
                return PreparedReview(run, "consistency", sources)
        if view.document.doc_type in EXECUTOR_TYPES:
            run = await self._service.start_run(document_id, "builder", latest.id)
            return PreparedReview(run, "executor", sources)  # the executor pass first (plan §5.3)
        run = await self._service.start_run(document_id, "review", latest.id)
        if view.document.doc_type in _FIX_LOOP_TYPES:
            return PreparedReview(run, "review-fix", sources)
        return PreparedReview(run, "review", sources, built)

    async def run_executor(self, run: RunRow) -> RunRow:
        """Do the work of builder run `run` on a plan: the executor pass (plan §5.3), one
        session for each work order (`_Passes.executor_pass_on`). Its questions are stored
        in `usage["builder"]`, as a builder run's, with the work orders whose session
        failed. The run fails only when the pass cannot start (a failed read)."""
        try:
            view = await self._service.document_view(run.document_id)
            assert view.latest_revision is not None  # a review request names a revision
            stored = StoredContent.model_validate(view.latest_revision.content)
            ancestors = await self._service.ancestors(run.document_id)
            record = await self._passes.executor_pass_on(
                view.document.title, stored, ancestors, None
            )
            tokens = record.pop("tokens")
            assert isinstance(tokens, dict)
            usage = {"prompts": dict(prompt_record()), "builder": record, **tokens}
            await self._service.succeed_run(run.id, run.document_id, 1, usage)
        except Exception as exc:  # noqa: BLE001 - as the reads of `run_review`
            return await self._sessions.fail(run, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        return await self._service.get_run(run.id)

    async def run_fix_step(self, document_id: UUID, findings: Sequence[ThreadRow]) -> RunRow | None:
        """The fix step of the loop: a `FIX_VERB` run on the latest revision, to its end. Its
        note names `findings` by their ids and first lines. None when it cannot start (a run
        started in the gap)."""
        open_prompt_record()  # the fix run's own record of prompt files
        messages = await self._service.thread_messages(document_id)
        lines = "\n".join(
            f"- {t.id}: "
            + next((m.body for m in messages if m.thread_id == t.id), "").split("\n", 1)[0][:300]
            for t in findings
        )
        doc = (await self._service.document_view(document_id)).document
        parent = self._declaration.document_type(doc.doc_type).parent
        assert parent is not None  # a plan's parent: its low-level TDD, or the TDD
        note = plan_fix_note(
            lines,
            "\n".join(f"- {line}" for line in describe_checks(self._declaration, doc.doc_type)),
            await self._sessions.routed_items(document_id),
            parent,
        )
        try:  # the lock first: no other run starts in the gap
            latest = (await self._service.document_view(document_id)).latest_revision
            assert latest is not None  # a review read a revision
            run = await self._service.start_run(document_id, FIX_VERB, latest.id)
        except Exception:
            logger.exception("document %s: the fix run did not start", document_id)
            return None
        try:
            sources = await self._sources_for(document_id, FIX_VERB)  # a fresh read budget
        except Exception as exc:  # noqa: BLE001 - as the reads of `run_review`
            return await self._sessions.fail(run, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        return await self.run_revise(run, note, sources)

    async def run_next_review(
        self,
        document_id: UUID,
        built: RunRow | None = None,
        *,
        after: str,
        follows: str | None,
    ) -> RunRow | None:
        """A review of the latest revision, to its end, with its own record of prompt files and
        a fresh read budget: the review step of the loop (the applied fix opened its request,
        `follows` is the loop's mark, `PENDING`; None when no loop follows), and the review
        after a builder, consistency or executor pass (`built`: the builder run that it sorts).
        `after` names the step before it, for the log ("the builder pass", "the fix"). The
        lock first: no other run starts in the gap. None when it cannot start, as
        `run_fix_step`."""
        open_prompt_record()  # the review's own record of prompt files
        try:
            latest = (await self._service.document_view(document_id)).latest_revision
            assert latest is not None
            review = await self._service.start_run(document_id, "review", latest.id)
        except Exception:
            logger.exception("document %s: the review after %s did not start", document_id, after)
            return None
        try:
            sources = await self._sources_for(document_id, "review")
        except Exception as exc:  # noqa: BLE001 - as the reads of `run_review`
            return await self._sessions.fail(review, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        return await self.run_review(review, sources, built, follows=follows)

    async def start_fix(
        self,
        document_id: UUID,
        stale: Sequence[Stale],
        pass_run: RunRow,
        sources: _Sources | None = None,
    ) -> RunRow:
        """Start the revise run (no item) that makes the `stale` blocks of consistency run
        `pass_run` agree (consistency-pass §4.3): its note lists each block by its label and
        mdid, with its TEXT and WHY, and it may only replace those blocks. `sources`: the
        pass's reads. Raises as `_start_revise`."""
        records = "\n\n".join(
            f"BLOCK: {s.label} (mdid:{s.block_id})\nTEXT: {s.text}\nWHY: {s.why}" for s in stale
        )
        return await self._start_revise(
            document_id,
            consistency_fix_note(records),
            "revise",
            sources,
            fix=frozenset(s.block_id for s in stale),
            pass_run=pass_run.id,
        )

    async def start_lookup(
        self,
        document_id: UUID,
        suggestion_id: UUID,
        fact: str,
        *,
        query: str | None = None,
        url: str | None = None,
    ) -> RunRow:
        """Start a web lookup of one marked `fact` of a waiting suggestion and return its
        `running` row (web-lookups §1, §3). `url` reads that page; else the search runs,
        with the approved `query` when the engine gates its searches, with none when the
        engine picks its own. Raises `ValueError` (lookups off, a fact the suggestion did not
        mark, a suggestion not waiting on this document, a wrong `query` or `url`, a scope the
        profile does not offer), `RunInProgress` and `DocumentNotFound`; nothing is stored
        when it raises."""
        open_prompt_record()
        if not self._web_lookups:
            raise ValueError("web lookups are off")
        row = next(
            (
                v.row
                for v in await self._service.suggestions(document_id)
                if v.row.id == suggestion_id
            ),
            None,
        )
        if row is None or row.state != "waiting":
            raise ValueError("the suggestion is not waiting on this document")
        fact = " ".join(fact.split())
        if fact not in unchecked_facts(row.reason):
            raise ValueError("the suggestion did not mark that fact as unchecked")
        if query is not None and url is not None:
            raise ValueError("give either a query or a url, not both")
        caps = self._engine.capabilities("lookup")
        allowed = limits_for(self._limits, "lookup").allowed_tools
        needed = "fetch_url" if url is not None else "web_search"
        if allowed is not None and needed not in allowed:
            # a lookup is its one web action: with no such tool it refuses to start
            raise ToolNotAllowed(
                f"lookup needs the tool {needed}, and the configuration does not allow it"
                " (allowed_tools of lookup)"
            )
        scope: WebScope
        mode: Literal["gated", "observed", "url"]
        if url is not None:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError("the url must start with http:// or https://")
            if caps.fetch_url is None:
                raise ValueError("the lookup profile cannot read a page")
            scope, mode = WebScope("url", url), "url"
        elif caps.web_search == "gated":
            if not query or not query.strip():
                raise ValueError("a search needs a query")
            scope, mode = WebScope("search", query.strip()), "gated"
        elif caps.web_search == "observed":
            if query is not None:
                raise ValueError("this engine picks its own queries; give no query")
            scope, mode = WebScope("search", fact), "observed"
        else:
            raise ValueError("the lookup profile cannot search the web")
        run = await self._service.start_run(document_id, "lookup", None)
        self._schedule(self.run_lookup(run, row, fact, scope, mode))
        return run

    async def run_builder(self, run: RunRow, sources: _Sources | None) -> RunRow:
        """Do the work of builder run `run` (design-review-loop §5), as `run_extract` does. A
        fresh planner session: attempt 1 sends the low-level TDD with its block markers and its
        ancestors under the size rule (`_Sessions.fit_first`, with no item threads), and the read
        tools of `sources`. The output's `questions` are stored in `usage["builder"]`."""

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_review` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            document = render_markdown(self._declaration, view.document.title, stored)
            tail = "" if sources is None else "\n\n" + sources.part(review=False)
            _, parent = await self._sessions.fit_first(
                view.document,
                stored,
                [document, builder_prompt("", None), tail],
                f"run {run.id}",
                verb="builder",
                with_items=False,
            )
            return builder_prompt(document, parent) + tail, self._builder

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> None:
            questions = output["questions"]
            assert isinstance(questions, list)  # the schema's shape
            built: dict[str, object] = {"questions": questions}
            if session.tool_limit_reached or (sources is not None and sources.budget_reached):
                built["tool_limit"] = True
            usage["builder"] = built
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)

        return await self._sessions.attempts(run, first_prompt, submit, sources)

    async def _parent_markdown(self, doc: DocumentRow) -> str | None:
        """What the document reads of its ancestors, with block markers: the parent's latest
        ratified revision, then each higher ancestor under a heading that names its type, as
        the ratification below pins it; None for a document without a ratified parent."""
        return "\n\n".join(await self._sessions.ancestor_markdowns(doc)) or None

    def _schedule(self, work: Coroutine[object, object, RunRow]) -> None:
        """Run `work` in the background, holding its task until it ends."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(_log_escaped)

    async def wait_idle(self) -> None:
        """Wait until every run this instance started has ended (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            # `gather` of finished tasks does not yield; without this a task that ended
            # but has not left the set yet would spin here, as its discard callback runs
            # only when the loop gets a turn.
            await asyncio.sleep(0)


def _today() -> str:
    """Today's date, `YYYY-MM-DD`, for a describe run's `as_of` (tests replace it)."""
    return date.today().isoformat()
