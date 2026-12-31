"""The routes: documents, blocks, suggestions, items, review, ratify, runs (journey §1, §5).

Transport only: every rule lives in `AuthoringService` and `DraftRunner`; a refusal they
raise is mapped to a status by `install_error_handlers`.
"""

import logging
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from binnacle_core import Actor, BinnacleError, DecisionNotFound, ItemNotFound
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from meridian.adapters.api.decisions import domain_first
from meridian.adapters.api.schemas import (
    Accepted,
    AcceptIn,
    AcceptItemIn,
    BlockEditIn,
    BlockOut,
    ChildOut,
    ChoiceOut,
    CommentIn,
    ComponentOut,
    ComponentRefOut,
    ComponentsOut,
    CoverageOut,
    Created,
    DecisionOut,
    DeclineIn,
    DescribeIn,
    DocRefOut,
    DocumentDetail,
    DocumentOut,
    DocumentSummary,
    ErrorOut,
    EvidenceSummaryOut,
    ExampleOut,
    GateOut,
    IntegrationOut,
    IntegrationPlanOut,
    IntegrationReadyOut,
    ItemOut,
    ItemPlaceOut,
    MoveIn,
    NeedOut,
    NewDocumentIn,
    NewItemIn,
    NotInQueueOut,
    NotReadyOut,
    OwnerBriefOut,
    PassageOut,
    PlacementOut,
    PlanFindingOut,
    PlanNeedsOut,
    ProblemOut,
    QueueEntryOut,
    QueueOut,
    QueuePreviewOut,
    Ratified,
    RatifyIn,
    ReadyOut,
    ReasonIn,
    RecordFieldOut,
    RejectIn,
    RejectItemIn,
    ReplyIn,
    ResearchCheckOut,
    ResearchChoiceIn,
    ResearchIn,
    ReviewIn,
    ReviseIn,
    RevisionOut,
    RunOut,
    SectionOut,
    StartChildIn,
    Started,
    SuggestionOut,
    SuggestionViewOut,
    SystemReviewOut,
    TierIn,
    WaitingGroupOut,
    WaitOut,
    WaitsOut,
    WaveOut,
)
from meridian.adapters.api.settings import SettingsPort
from meridian.adapters.api.telemetry import PortalTelemetry
from meridian.application.assistants.actions.content import (
    DESCRIBE_SECTION,
    can_research,
    research_waits,
)
from meridian.application.assistants.actions.design import can_design
from meridian.application.assistants.actions.details import can_design_details
from meridian.application.assistants.actions.low_level import can_low_level_design
from meridian.application.assistants.actions.plans import plan_waits
from meridian.application.assistants.actions.table import next_follows, words
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import integration_not_ready
from meridian.application.authoring import (
    RESEARCH_SECTION,
    AuthoringService,
    BlockEdit,
    ChecksFailed,
    QueueView,
    RatificationRefused,
    WorkQueueService,
    can_defer,
    detail_sections,
    only_research,
    render_markdown,
)
from meridian.application.authoring.content import gating_ratings, open_items
from meridian.application.authoring.examples import Example
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.page import DecisionPages
from meridian.application.decisions.pin_pass import PinPass
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.promotion import Promoter
from meridian.application.decisions.record import DecisionRecorder
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.decisions.revise import DecisionReviser
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.development.ports import DevelopmentRefused
from meridian.application.development.service import DevelopmentService
from meridian.application.docmodel import choice_section, load_declaration
from meridian.application.docmodel.dependencies import (
    NO_PROVIDER,
    ComponentDocs,
    Need,
    component_edges,
    find_cycles,
    needed_by,
    operations_not_built,
    steps,
    unknown_providers,
    work_order_needs,
)
from meridian.application.docmodel.integration import (
    integration_work_order_section,
    key_flows,
    proven_elsewhere,
    system_scenarios_id,
)
from meridian.application.docmodel.queue import (
    INTEGRATION,
    MoveRefused,
    QueueCycle,
    Waiting,
    not_queued_text,
    refusal,
)
from meridian.application.docmodel.work_orders import refs, with_ids, work_order_section
from meridian.application.domains.service import DomainsService
from meridian.application.improvement.improvements import Improvements
from meridian.application.improvement.versions import PromptVersions
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import (
    DocumentRow,
    EvidenceCheck,
    ProposalPending,
    RunInProgress,
    RunRow,
    StaleBase,
    SuggestionOutOfDate,
    ThreadRow,
)
from meridian.application.projects.service import ProjectsService
from meridian.application.review_quality import ReviewQuality
from meridian.application.sweep import DecisionSweep, DomainOpen, NoOpenRequest
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, type_name

_log = logging.getLogger(__name__)

#: The name the pages give the integration plan's entries (stored as `INTEGRATION`).
_INTEGRATION_NAME = "Integration plan"


@dataclass(frozen=True)
class AppDeps:
    """What the app is built around (injected, never global)."""

    service: AuthoringService
    coordinator: RunCoordinator
    declaration: Declaration
    operator: Actor
    portal_origin: str
    queue: WorkQueueService
    sweep: DecisionSweep | None = None
    settings: SettingsPort | None = None
    systems: SystemsService | None = None
    placement: PlacementStep | None = None
    tickets: TicketService | None = None
    development: DevelopmentService | None = None
    domains: DomainsService | None = None
    waiting: WaitingDecisions | None = None
    promoter: Promoter | None = None
    catalog: ScopeCatalog | None = None
    promoted: PromotedDecisions | None = None
    pages: DecisionPages | None = None
    rescope: ScopeChanger | None = None
    reviser: DecisionReviser | None = None
    recorder: DecisionRecorder | None = None
    discarder: Discarder | None = None
    pin_pass: PinPass | None = None
    deferrals: Deferrals | None = None
    portal_telemetry: PortalTelemetry | None = None
    review_quality: ReviewQuality | None = None
    improvements: Improvements | None = None
    prompt_versions: PromptVersions | None = None
    projects: ProjectsService | None = None


_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (400, 404, 409)}


#: A save re-checks the content it stores, so accept can answer 422 with the findings.
_SAVE_ERRORS: dict[int | str, dict[str, Any]] = {**_ERRORS, 422: {"model": ErrorOut}}


def _run_out(run: RunRow) -> RunOut:
    doing, noun = words(run.verb)
    return RunOut(
        id=run.id,
        verb=run.verb,
        doing=doing,
        noun=noun,
        next_follows=next_follows(run.verb),
        state=run.state,
        reason=run.reason,
        attempts=run.attempts,
        started_at=run.started_at,
        ended_at=run.ended_at,
        result=result if isinstance(result := (run.usage or {}).get("result"), str) else None,
        explain_pending=_explain_pending(run),
        owner_brief_pending=_explain_pending(run, "owner_brief"),
        fix_loop_pending=_explain_pending(run, "fix_loop"),
    )


#: How long after a review ends its explain session can still write (readable-items §3.6:
#: 300 seconds at most, and a margin); past it the page stops waiting (a restart lost it).
_EXPLAIN_WAIT = timedelta(seconds=330)


def _explain_pending(run: RunRow, key: str = "explain") -> bool:
    """Whether review run `run` succeeded and its explain session (or its owner brief session,
    `key` "owner_brief": the same time rule, owner-brief §3.1) has not written its usage."""
    explain = (run.usage or {}).get(key)
    return (
        run.state == "succeeded"
        and isinstance(explain, dict)
        and explain.get("state") == "running"
        and run.ended_at is not None
        and datetime.now(UTC) - run.ended_at < _EXPLAIN_WAIT
    )


def _examples_failed(runs: Sequence[RunRow]) -> str | None:
    """Why the newest review that succeeded has no examples (MERIDIAN-295); None: its session
    did not fail, or there was none. `runs`: newest first."""
    last = next((r for r in runs if r.is_a("review") and r.state == "succeeded"), None)
    examples = None if last is None else (last.usage or {}).get("examples")
    if not isinstance(examples, dict) or examples.get("state") != "failed":
        return None
    return str(examples.get("reason"))


@dataclass(frozen=True)
class _ComponentView:
    """The documents of a TDD's components: its content, the names of its components, the
    low-level TDD and plan rows of each, and the content of both (`component_documents`)."""

    tdd_id: UUID
    tdd: Mapping[str, Sequence[object]]
    names: Mapping[str, str]  # component id -> name, in the TDD's order
    rows: Mapping[str, tuple[DocumentRow, DocumentRow | None]]
    parts: Sequence[ComponentDocs]


def _summary(doc: DocumentRow, running: RunRow | None) -> DocumentSummary:
    return DocumentSummary(
        id=doc.id,
        doc_type=doc.doc_type,
        title=doc.title,
        parent_id=doc.parent_id,
        state=doc.state,
        running_run=None if running is None else _run_out(running),
    )


def _item_out(
    thread: ThreadRow,
    section: str | None,
    replies: list[str],
    doc_type: str,
    origin: str | None = None,
    owner_replied: bool = False,
    reply_authors: list[str] | None = None,
    gating: frozenset[str] = frozenset(),
    current: Collection[UUID] = (),
) -> ItemOut:
    """`current`: the ids of the open examples that are not out of date."""
    example = Example.of(thread)
    return ItemOut(
        id=thread.id,
        kind=thread.kind,
        item_class=thread.class_,
        severity=thread.severity,
        block_id=thread.block_id,
        section=section,
        text=(replies or [""])[0],
        state=thread.state,
        reason=thread.state_reason,
        reopened=thread.reopened_at is not None,
        can_defer=can_defer(
            doc_type,
            thread.severity,
            routed=thread.origin_document_id is not None,
            class_=thread.class_,
        ),
        replies=replies,
        owner_replied=owner_replied,
        origin=origin,
        explanation=thread.explanation,
        gates=thread.severity in gating,
        reply_authors=reply_authors or [],
        created_at=thread.created_at,
        raised_by=by
        if isinstance(by := (thread.anchor_meta or {}).get("raised_by"), str)
        else None,
        example=None
        if example is None
        else ExampleOut.model_validate({**example.as_json(), "current": thread.id in current}),
    )


def _document_out(declaration: Declaration, doc: DocumentRow) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        doc_type=doc.doc_type,
        type_title=declaration.document_type(doc.doc_type).title,
        prefix=doc.prefix,
        title=doc.title,
        brief_problem=doc.brief_problem,
        brief_proposal=doc.brief_proposal,
        parent_id=doc.parent_id,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


_META = frozenset({"id", "block_id", "authored_by"})


def _sections(declaration: Declaration, content: object) -> list[SectionOut]:
    """The latest revision as sections of blocks, for the page's block editor."""
    stored = StoredContent.model_validate(content)
    out = []
    doc_type = declaration.document_type(stored.document_type)
    featured = detail_sections(doc_type)
    for section in doc_type.sections:
        if section.part == "narrative":
            blocks = [
                BlockOut(block_id=str(b.block_id), markdown=b.markdown, fields=None, label="")
                for b in stored.narrative.get(section.id, ())
            ]
        else:
            blocks = [
                BlockOut(
                    block_id=str(i["block_id"]),
                    markdown=None,
                    fields={k: v for k, v in i.items() if k not in _META},
                    label=str(i.get("id", "")),
                )
                for i in stored.structured.get(section.id, ())
            ]
        out.append(
            SectionOut(
                id=section.id,
                title=section.title,
                part=section.part,
                blocks=blocks,
                list_fields=[f.name for f in section.item.fields if f.many] if section.item else [],
                shape_fields=[f.name for f in section.item.fields if f.type == "shape"]
                if section.item
                else [],
                item_fields=[f.name for f in section.item.fields] if section.item else [],
                block_fields=[f.name for f in section.item.fields if f.type == "block"]
                if section.item
                else [],
                record_fields={
                    f.name: [RecordFieldOut(name=sub.name, many=sub.many) for sub in f.fields]
                    for f in section.item.fields
                    if f.type == "records"
                }
                if section.item
                else {},
                system_filled=section.populated_by != "agent",
                has_details=section.id in featured,
                choice=ChoiceOut(**section.choice.model_dump()) if section.choice else None,
            )
        )
    return out


def _block_sections(declaration: Declaration, content: object) -> dict[str, tuple[int, str]]:
    """Each block id of the revision, the section's header included, mapped to the
    section's place in the declaration and its title. The document's own header is first."""
    stored = StoredContent.model_validate(content)
    out: dict[str, tuple[int, str]] = {stored.document_header: (-1, "Whole document")}
    for place, section in enumerate(declaration.document_type(stored.document_type).sections):
        ids: list[object] = [stored.section_headers.get(section.id)]
        ids += [b.block_id for b in stored.narrative.get(section.id, ())]
        ids += [i["block_id"] for i in stored.structured.get(section.id, ())]
        out.update({str(i): (place, section.title) for i in ids if i is not None})
    return out


def _shown(value: object) -> str:
    """A field value as text: a shape as `shape — k: v; …` (the core `_value` is private and
    writes `shape: k=v`), a list joined with ", "."""
    if isinstance(value, Mapping):
        rest = "; ".join(f"{k}: {v}" for k, v in value.items() if k != "shape")
        return f"{value['shape']} — {rest}" if "shape" in value else rest
    if isinstance(value, list):
        return ", ".join(map(_shown, value))  # a records field: its records as `k: v; …`
    return "" if value is None else str(value)


def _item_text(fields: Mapping[str, object]) -> str:
    """`label — field: value; …`, lists joined with ", " (the page's `blockText` style)."""
    shown = {k: v for k, v in fields.items() if k not in _META and k != "label"}
    text = "; ".join(f"{k}: {_shown(v)}" for k, v in shown.items())
    label = fields.get("label") or fields.get("id")
    return f"{label} — {text}" if label else text


def _evidence_summary(rows: Sequence[EvidenceCheck]) -> EvidenceSummaryOut | None:
    """The page's summary line of the latest review run's evidence rows; None without one."""
    if not rows:
        return None
    results = [r.result for r in rows]
    commits = {r.commit_checked for r in rows if r.commit_checked}
    return EvidenceSummaryOut(
        commit=next(iter(commits)) if len(commits) == 1 else None,
        sources=len(commits),
        checked_at=min(r.checked_at for r in rows if r.checked_at is not None),
        verified=results.count("verified"),
        current=results.count("current"),
        changed_true=results.count("changed-true"),
        findings=results.count("finding"),
    )


def _passages(declaration: Declaration, parent: StoredContent | None) -> list[PassageOut]:
    """Every narrative block and structured item of `parent`, in document order, as text a
    `block` field's picker shows: the markdown as authored, an item as `_item_text`."""
    if parent is None:
        return []
    out = []
    for section in declaration.document_type(parent.document_type).sections:
        texts: list[tuple[object, str]] = [
            (b.block_id, b.markdown) for b in parent.narrative.get(section.id, ())
        ]
        texts += [(i["block_id"], _item_text(i)) for i in parent.structured.get(section.id, ())]
        out += [PassageOut(block_id=str(b), section=section.title, text=t) for b, t in texts]
    return out


def _changes_markdown(
    declaration: Declaration,
    doc_type: str,
    changes: list[dict[str, object]],
    latest: StoredContent | None,
) -> str:
    """One line per change against `latest`: the action, the section title, the target
    (the item id, or the start of the old block's text), then the new text or fields."""
    sections = declaration.document_type(doc_type)
    targets: dict[str, str] = {}
    if latest is not None:
        for blocks in latest.narrative.values():
            targets |= {str(b.block_id): f"“{b.markdown[:100]}”" for b in blocks}
        for items in latest.structured.values():
            targets |= {
                str(i["block_id"]): str(i["id"]) if i.get("id") else f"“{_item_text(i)[:100]}”"
                for i in items
            }
    lines = []
    for change in changes:
        try:
            title = sections.section(str(change.get("section"))).title
        except KeyError:
            title = str(change.get("section"))
        action = change.get("action")
        block = change.get("after" if action == "insert" else "block_id")
        target = targets.get(str(block), str(block)) if block is not None else None
        item = change.get("item")
        new = _item_text(dict(item)) if isinstance(item, dict) else change.get("markdown") or ""
        if action == "delete":
            lines.append(f"- delete in {title}: {target}")
        elif action == "insert":
            where = f"after {target}" if target else "at the end"
            lines.append(f"- insert in {title} {where}: {new}")
        else:
            lines.append(f"- {action} in {title}: {target} → {new}")
    return "\n".join(lines)


def install_error_handlers(app: FastAPI) -> None:
    """Map the core's refusals to statuses (most specific class wins)."""

    def reply(
        status: int, detail: str, findings: list[dict[str, object]] | None = None
    ) -> Response:
        body: dict[str, object] = {"detail": detail}
        if findings is not None:
            body["findings"] = findings
        return JSONResponse(body, status_code=status)

    @app.exception_handler(RunInProgress)
    async def _in_progress(_: Request, exc: RunInProgress) -> Response:
        return reply(409, "A run is already working on this document")

    @app.exception_handler(NoOpenRequest)
    async def _no_request(_: Request, exc: NoOpenRequest) -> Response:
        return reply(409, "This decision has no open promotion request")

    @app.exception_handler(ProposalPending)
    async def _pending(_: Request, exc: ProposalPending) -> Response:
        return reply(409, "A suggestion is waiting; accept or reject it first.")

    @app.exception_handler(ChecksFailed)
    async def _checks(_: Request, exc: ChecksFailed) -> Response:
        return reply(422, str(exc), [f.model_dump() for f in exc.findings])

    @app.exception_handler(SuggestionOutOfDate)
    async def _out_of_date(_: Request, exc: SuggestionOutOfDate) -> Response:
        return reply(
            409, "This suggestion is out of date: its block changed. Ask again with Revise."
        )

    @app.exception_handler(StaleBase)
    async def _stale(_: Request, exc: StaleBase) -> Response:
        return reply(409, "The document changed since you opened it; reload and try again.")

    @app.exception_handler(RatificationRefused)
    async def _ratification(_: Request, exc: RatificationRefused) -> Response:
        return reply(409, exc.reason)

    @app.exception_handler(DecisionNotFound)
    @app.exception_handler(ItemNotFound)
    async def _binnacle_missing(_: Request, exc: BinnacleError) -> Response:
        return reply(404, str(exc) or "Not found")

    @app.exception_handler(BinnacleError)
    async def _binnacle(_: Request, exc: BinnacleError) -> Response:
        return reply(409, str(exc) or type(exc).__name__)

    @app.exception_handler(LookupError)
    async def _missing(_: Request, exc: LookupError) -> Response:
        return reply(404, str(exc) or "Not found")

    @app.exception_handler(ValueError)
    @app.exception_handler(QueueCycle)
    @app.exception_handler(MoveRefused)
    async def _refused(_: Request, exc: Exception) -> Response:
        return reply(400, str(exc))


def documents_router(deps: AppDeps) -> APIRouter:
    router = APIRouter()
    service = deps.service

    async def running_run(document_id: UUID) -> RunRow | None:
        runs = await service.runs_for(document_id)
        return runs[0] if runs and runs[0].state == "running" else None

    async def refuse_while_running(document_id: UUID) -> None:
        """A decision made while a run works answers 409, not "no live suggestion": the
        store's run lock refuses the write too, but only after it looked for the proposal."""
        if await running_run(document_id) is not None:
            raise RunInProgress(str(document_id))

    @router.get("/documents", summary="List documents, newest first")
    async def list_documents() -> list[DocumentSummary]:
        docs = await service.list_documents()
        running = {run.document_id: run for run in await service.running_runs()}
        return [_summary(doc, running.get(doc.id)) for doc in docs]

    @router.post(
        "/documents",
        status_code=201,
        responses=_ERRORS,
        summary="Create a PRD and start its research; its draft follows (research.md §4.7)",
    )
    async def create_document(body: NewDocumentIn) -> Created:
        # the checks that can refuse the start come before the PRD exists: a refused start
        # must not leave a PRD with no run, and a retry must not make a second one
        if body.skip_research is not None and not body.skip_research.strip():
            raise ValueError("A skip needs the owner's reason")
        if body.skip_research is not None and body.sources:
            raise ValueError("Give sources for the research or a skip, not both")
        if unknown := sorted(set(body.sources) - set(deps.coordinator.runner.source_names)):
            raise ValueError(f"unknown source {unknown[0]!r}")
        write = None
        if deps.projects is not None:
            write = deps.projects.creation(body.system_id, body.new_system)
        elif body.system_id is not None or body.new_system is not None:
            raise HTTPException(503, "Projects are not set up")
        doc = await service.create_document(
            doc_type="prd",
            title=body.title,
            prefix=body.prefix,
            brief_problem=body.brief_problem,
            brief_proposal=body.brief_proposal,
            actor=deps.operator,
            write=write,
        )
        if body.skip_research is not None:  # the owner's skip: each first draft carries it
            await service.research.skip_research(doc.id, body.skip_research, deps.operator)
            async with deps.coordinator.use() as runner:
                run = await runner.start_prd_draft(doc.id)
        else:
            run = await deps.coordinator.start_prd(doc.id, body.sources)
        return Created(document_id=doc.id, run=_run_out(run))

    async def component_view(tdd_id: UUID) -> _ComponentView:
        """What the dependencies of a TDD's components are computed from, read when asked."""
        tdd = (await service.document_view(tdd_id)).latest_revision
        content = {} if tdd is None else StoredContent.model_validate(tdd.content).structured
        names = {str(c["id"]): str(c.get("name", "")) for c in content.get("components", ())}
        rows: dict[str, tuple[DocumentRow, DocumentRow | None]] = {}
        for low in await service.component_children(tdd_id):
            if low.component is not None:
                plans = await service.children_of(low.id)
                rows[low.component] = (low, plans[0] if plans else None)
        return _ComponentView(
            tdd_id, content, names, rows, await service.component_documents(tdd_id)
        )

    async def waiting(document_id: UUID) -> int:
        """The open items that wait on the owner: the ones that gate, then open questions."""
        latest, open_threads = await service.latest_and_open_threads(document_id)
        version = None if latest is None else latest.declaration_version
        return open_items(version, [(t.severity, t.kind) for t in open_threads])

    def need_out(view: _ComponentView, need: Need) -> NeedOut:
        plan = view.rows.get(need.component, (None, None))[1]
        return NeedOut(
            component=need.component,
            component_name=view.names.get(need.component, ""),
            work_orders=list(need.work_orders),
            operations=list(need.operations),
            gap=need.gap,
            plan_id=None if plan is None else plan.id,
            plan_state=None if plan is None else plan.state,
        )

    async def plan_needs(doc: DocumentRow) -> PlanNeedsOut | None:
        low = None if doc.parent_id is None else await service.document_view(doc.parent_id)
        if low is None or low.document.component is None or low.document.parent_id is None:
            return None
        component = low.document.component
        view = await component_view(low.document.parent_id)
        needs = work_order_needs(deps.declaration, view.tdd, view.parts, component)
        merged: dict[tuple[str, str | None], list[set[str]]] = {}
        for need in (n for found in needs.values() for n in found):
            both = merged.setdefault((need.component, need.gap), [set(), set()])
            both[0].update(need.work_orders)
            both[1].update(need.operations)
        order = {c: n for n, c in enumerate(view.names)}  # the TDD order; an unknown one last
        return PlanNeedsOut(
            work_orders={
                order: [need_out(view, n) for n in found] for order, found in needs.items()
            },
            components=[
                need_out(view, Need(c, tuple(sorted(o)), tuple(sorted(ops)), gap))
                for (c, gap), (o, ops) in sorted(
                    merged.items(),
                    key=lambda m: (order.get(m[0][0], len(order)), m[0][0], m[0][1] or ""),
                )
            ],
            needed_by=[
                ComponentRefOut(
                    id=c,
                    name=view.names.get(c, ""),
                    plan_id=None if (p := view.rows.get(c, (None, None))[1]) is None else p.id,
                    plan_state=None if p is None else p.state,
                )
                for c in needed_by(deps.declaration, view.tdd, view.parts, component)
            ],
        )

    @router.get(
        "/documents/{document_id}/components",
        responses=_ERRORS,
        summary="The components of a TDD: their build steps, needs, cycles and open problems",
    )
    async def get_components(document_id: UUID) -> ComponentsOut:
        doc = (await service.document_view(document_id)).document
        if doc.doc_type != "tdd":
            raise ValueError("not a TDD")
        view = await component_view(document_id)
        decl, ids = deps.declaration, list(view.names)
        order = {c: n for n, c in enumerate(ids)}
        edges = sorted(
            component_edges(decl, view.tdd, view.parts),
            key=lambda e: (order.get(e[0], len(order)), order.get(e[1], len(order))),
        )
        found = steps(ids, edges)
        orders = work_order_section(decl.document_type("plan"))
        out = []
        for c in ids:
            low, plan = view.rows.get(c, (None, None))
            content = next((p.plan for p in view.parts if p.component == c), None) or {}
            out.append(
                ComponentOut(
                    id=c,
                    name=view.names[c],
                    step=found.get(c),
                    low_level_id=None if low is None else low.id,
                    low_level_state=None if low is None else low.state,
                    plan_id=None if plan is None else plan.id,
                    plan_state=None if plan is None else plan.state,
                    work_order_count=0 if orders is None else len(content.get(orders.id, ())),
                    waiting=(0 if low is None else await waiting(low.id))
                    + (0 if plan is None else await waiting(plan.id)),
                    needs=[b for a, b in edges if a == c],
                    needed_by=[a for a, b in edges if b == c],
                )
            )
        cycles = find_cycles(edges)
        problems = [
            ProblemOut(
                kind="cycle",
                text=f"Cycle: {' → '.join(view.names.get(n, n) for n in (*cycle, cycle[0]))}."
                " Fix it in the TDD.",
                document_id=document_id,
            )
            for cycle in cycles
        ]
        for c in ids:
            low, plan = view.rows.get(c, (None, None))
            name = view.names[c]
            if low is None:
                problems.append(
                    ProblemOut(
                        kind="no-low-level",
                        text=f"{name}: no low-level TDD",
                        document_id=document_id,
                    )
                )
            elif plan is None:
                problems.append(
                    ProblemOut(kind="no-plan", text=f"{name}: no plan", document_id=low.id)
                )
            elif plan.state != "ratified":
                problems.append(
                    ProblemOut(
                        kind="plan-not-ratified",
                        text=f"{name}: the plan is not ratified",
                        document_id=plan.id,
                    )
                )
        for part in view.parts:
            low = view.rows[part.component][0]
            problems += [
                ProblemOut(
                    kind="not-built",
                    text=f"{view.names.get(part.component, part.component)}: no flow builds {op}",
                    document_id=low.id,
                )
                for op in operations_not_built(
                    decl, view.tdd, part.low_level or {}, part.component, view.parts
                )
            ]
        problems += [
            ProblemOut(
                kind="provider-unknown", text=f"{contract}: {NO_PROVIDER}", document_id=document_id
            )
            for contract in unknown_providers(decl, view.tdd, view.parts)
        ]
        integration, plan_out = await service.integration_plan_of(document_id), None
        if integration is None:
            problems.append(
                ProblemOut(
                    kind="no-integration-plan",
                    text="The integration plan is not written.",
                    document_id=None,
                )
            )
        else:
            if integration.state != "ratified":
                problems.append(
                    ProblemOut(
                        kind="integration-plan-not-ratified",
                        text="The integration plan is not ratified.",
                        document_id=integration.id,
                    )
                )
            latest = (await service.document_view(integration.id)).latest_revision
            content = (
                {} if latest is None else StoredContent.model_validate(latest.content).structured
            )
            plan_type = decl.document_type(integration.doc_type)
            iwo, sys = integration_work_order_section(plan_type), system_scenarios_id(plan_type)
            plan_out = IntegrationPlanOut(
                id=integration.id,
                state=integration.state,
                scenario_count=0 if sys is None else len(content.get(sys, ())),
                work_order_count=0 if iwo is None else len(content.get(iwo.id, ())),
                waiting_items=await waiting(integration.id),
                waiting_suggestions=sum(
                    v.row.state == "waiting" for v in await service.suggestions(integration.id)
                ),
                running=any(r.state == "running" for r in await service.runs_for(integration.id)),
            )
        not_ready = integration_not_ready(*await service.queue_preview(document_id))
        reason = await deps.coordinator.runner.integration_refusal(document_id, not_ready)
        return ComponentsOut(
            components=out,
            edges=[list(e) for e in edges],
            cycles=[list(c) for c in cycles],
            problems=problems,
            integration_plan=plan_out,
            integration_ready=IntegrationReadyOut(
                ready=reason is None,
                not_ready=[
                    NotReadyOut(component=c, name=name, reason=why)  # type: ignore[arg-type]  # `_NOT_READY`'s words
                    for c, name, why in not_ready
                ],
                reason=reason,
            ),
            system_review=None
            if integration is None
            else await system_review_out(view, integration),
            system_review_ready=await system_review_ready(document_id),
        )

    async def system_review_ready(tdd_id: UUID) -> ReadyOut:
        reason = await deps.coordinator.runner.system_review_refusal(tdd_id)
        dependencies, scenarios = await deps.coordinator.runner.system_review_counts(tdd_id)
        return ReadyOut(
            ready=reason is None, reason=reason, dependencies=dependencies, scenarios=scenarios
        )

    async def system_review_out(view: _ComponentView, integration: DocumentRow) -> SystemReviewOut:
        """The integration plan's review of all plans, its findings with their homes."""
        status = await service.plan_review.system_review_status(integration.id)
        runs = await service.runs_for(integration.id)
        running = any(r.is_a("system-review") and r.state == "running" for r in runs)
        component = {doc.id: c for c, pair in view.rows.items() for doc in pair if doc is not None}

        def named(doc: DocumentRow) -> str:
            if doc.id == integration.id:
                return "Integration plan"
            return view.names.get(component.get(doc.id, ""), "") or doc.title

        gating = {r.id for r in deps.declaration.ratings if r.ratification != "none"}
        open_: list[PlanFindingOut] = []
        closed: list[PlanFindingOut] = []
        for thread in await service.plan_review.system_review_threads(integration.id):
            home = (await service.document_view(thread.document_id)).document
            latest = (await service.document_view(home.id)).latest_revision
            entries = [] if latest is None else StoredContent.model_validate(latest.content).structured.values()  # fmt: skip
            item = next(
                (
                    str(e.get("id"))
                    for es in entries
                    for e in es
                    if str(e.get("block_id")) == thread.block_id
                ),
                None,
            )
            notes = [
                m.body for m in await service.thread_messages(home.id) if m.thread_id == thread.id
            ]
            (open_ if thread.state == "open" else closed).append(
                PlanFindingOut(
                    document_id=home.id,
                    document_name=named(home),
                    document_type=type_name(home.doc_type),
                    document_state=home.state,
                    block_id=thread.block_id,
                    item=item,
                    rating=thread.severity,
                    gates=thread.severity in gating,
                    note=(notes or [""])[0],
                    state=thread.state,
                    reason=thread.state_reason,
                )
            )
        changed = []
        for doc_id in status.changed:
            doc = (await service.document_view(doc_id)).document
            changed.append(DocRefOut(id=doc.id, name=named(doc), document_type=type_name(doc.doc_type)))  # fmt: skip
        last, failed = status.last, status.failed
        counts = (last.sources or {}) if last is not None else {}
        state: Literal["none", "running", "done", "out-of-date", "failed"] = (
            "running"
            if running
            else "failed"
            if failed is not None
            else "none"
            if last is None
            else "out-of-date"
            if not status.current
            else "done"
        )
        return SystemReviewOut(
            state=state,
            reviewed_at=None if last is None else last.ended_at,
            dependencies=int(str(counts.get("dependencies", 0))),
            scenarios=int(str(counts.get("scenarios", 0))),
            open=open_,
            closed=closed,
            changed=changed,
            failed_reason=None if failed is None else failed.reason,
        )

    async def integration_out(tdd_id: UUID, orders: Sequence[object]) -> IntegrationOut:
        """An integration plan's waits by component, the criteria that the low-level TDDs, at
        their latest ratification, say are proven elsewhere, and the names of the TDD's key
        flows and components."""
        view = await component_view(tdd_id)
        by_prefix = {low.prefix: c for c, (low, _) in view.rows.items()}
        order = {c: n for n, c in enumerate(view.names)}
        waits: dict[str, list[WaitsOut]] = {}
        for wo_id, item in with_ids(orders).items():
            groups: dict[str, list[WaitOut]] = {}
            for wait in refs(item, "waits"):
                # the id's middle part is the prefix of its low-level TDD: WO-PRI4-02 -> PRI4
                c = by_prefix.get(wait.partition("-")[2].rpartition("-")[0], "")
                plan = view.rows.get(c, (None, None))[1]
                groups.setdefault(c, []).append(
                    WaitOut(id=wait, plan_id=None if plan is None else plan.id)
                )
            waits[wo_id] = [
                WaitsOut(component=c, name=view.names.get(c, ""), work_orders=found)
                for c, found in sorted(groups.items(), key=lambda g: order.get(g[0], len(order)))
            ]
        parts, _ = await service.ratified_parts(tdd_id)
        elsewhere: dict[str, str] = {}
        for c, criterion in proven_elsewhere(deps.declaration, parts):
            elsewhere.setdefault(criterion, view.names.get(c) or c)
        flows = {
            i: str(f.get("name", "")) for i, f in key_flows(deps.declaration, view.tdd).items()
        }
        return IntegrationOut(
            waits=waits, proven_elsewhere=elsewhere, names={**flows, **view.names}
        )

    async def fixer(tdd_id: UUID) -> Callable[[str, str], UUID]:
        """The document that fixes a cause of a component: the TDD, the low-level TDD or the
        plan."""
        rows = (await component_view(tdd_id)).rows

        def fix_at(component: str, kind: str) -> UUID:
            low, plan = rows.get(component, (None, None))
            if kind == "plan-not-ratified" and plan is not None:
                return plan.id
            return tdd_id if kind == "no-low-level" or low is None else low.id

        return fix_at

    def not_in_queue(
        status: Mapping[str, str], names: Mapping[str, str], fix_at: Callable[[str, str], UUID]
    ) -> list[NotInQueueOut]:
        return [
            NotInQueueOut(
                component=c,
                name=names.get(c, ""),
                reason=r,  # type: ignore[arg-type]  # not "queued": the filter below
                document_id=fix_at(c, r),
            )
            for c, r in status.items()
            if r != "queued"
        ]

    async def queue_out(view: QueueView) -> QueueOut:
        fix_at = await fixer(view.tdd_id)
        names = view.names
        entries = view.entries

        def name_of(component: str) -> str:
            return _INTEGRATION_NAME if component == INTEGRATION else names.get(component, "")

        integration = []
        if view.integration is not None:
            doc = await service.integration_plan_of(view.tdd_id)
            integration = [
                NotInQueueOut(
                    component=INTEGRATION,
                    name=_INTEGRATION_NAME,
                    reason=view.integration,  # type: ignore[arg-type]  # QueueView's two reasons
                    document_id=None if doc is None else doc.id,
                )
            ]

        def gap_fix(provider: str) -> UUID:
            """The provider's low-level TDD, where the flow is missing; the TDD names a
            provider that is not known."""
            return fix_at(provider, "gap") if provider else view.tdd_id

        groups: dict[tuple[str, str, str, str], list[str]] = {}
        for e in entries:
            if e.waiting is not None:
                key = (e.ref[0], e.waiting.kind, e.waiting.subject, e.waiting.component)
                groups.setdefault(key, []).append(e.ref[1])
        return QueueOut(
            built_at=view.built_at,
            built_by=view.built_by,
            plans=[
                ComponentRefOut(id=c, name=names.get(c, ""), plan_id=p, plan_state="ratified")
                for c, p in view.plan_ids.items()
                if c != INTEGRATION  # the plans are the components' plans
            ],
            not_in_queue=[*not_in_queue(view.status, names, fix_at), *integration],
            waves=[
                WaveOut(
                    wave=n,
                    entries=[
                        QueueEntryOut(
                            plan_id=view.plan_ids[e.ref[0]],
                            work_order=e.ref[1],
                            title=e.title,
                            component=e.ref[0],
                            component_name=name_of(e.ref[0]),
                            needs=[w if c == e.ref[0] else f"{c}/{w}" for c, w in e.needs],
                            moved=e.moved,
                            earlier=refusal(entries, e.ref, "earlier"),
                            later=refusal(entries, e.ref, "later"),
                            tier=e.tier,
                            tier_reason=e.tier_reason,
                            tier_set=e.tier_set,
                        )
                        for e in entries
                        if e.wave == n
                    ],
                )
                for n in sorted({e.wave for e in entries if e.wave is not None})
            ],
            waiting=[
                WaitingGroupOut(
                    component=c,
                    component_name=name_of(c),
                    kind=kind,
                    subject=subject,
                    subject_name=(
                        f"{subject.partition('/')[2]} of the {name_of(subject.partition('/')[0])}"
                        if kind == "waits-on"
                        else not_queued_text(
                            Waiting("wait-not-queued", subject, provider), names, view.status
                        )
                        if kind == "wait-not-queued"
                        else names.get(subject, subject)
                    ),
                    provider_name=names.get(provider, "")
                    if kind in ("gap", "wait-not-queued")
                    else "",
                    document_id=None
                    if kind == "waits-on"
                    else gap_fix(provider)
                    if kind == "gap"
                    # the wait's plan, else its low-level TDD (`fix_at`'s rule)
                    else fix_at(provider, "plan-not-ratified")
                    if kind == "wait-not-queued"
                    else fix_at(subject, kind),
                    work_orders=wos,
                )
                for (c, kind, subject, provider), wos in groups.items()
            ],
            notices=list(view.notices),
            notes=list(view.notes),
        )

    async def placed(document_id: UUID, *, try_now: bool) -> PlacementOut:
        if deps.placement is None:
            raise HTTPException(503, "Placement is not set up")
        await service.document(document_id)  # 404 for a document that does not exist
        step = deps.placement
        found = await (step.try_now(document_id) if try_now else step.state(document_id))
        return PlacementOut(state=found.state, error=found.error, entries=found.entries)

    @router.get(
        "/documents/{document_id}/placement",
        responses=_ERRORS,
        summary="Whether the planned entries of a ratified TDD are made in Systems",
    )
    async def get_placement(document_id: UUID) -> PlacementOut:
        return await placed(document_id, try_now=False)

    @router.post(
        "/documents/{document_id}/placement/try",
        responses=_ERRORS,
        summary="Try to make the planned entries of a TDD in Systems now",
    )
    async def try_placement(document_id: UUID) -> PlacementOut:
        return await placed(document_id, try_now=True)

    @router.get(
        "/documents/{document_id}/queue",
        responses=_ERRORS,
        summary="The work queue of a TDD: its work orders in waves, or waiting",
    )
    async def get_queue(document_id: UUID) -> QueueOut:
        view = await deps.queue.view(document_id)
        if view is None:
            raise LookupError("No work queue yet")
        return await queue_out(view)

    @router.get(
        "/documents/{document_id}/queue/preview",
        responses=_ERRORS,
        summary="What a build of the work queue would read now: the components not in it",
    )
    async def preview_queue(document_id: UUID) -> QueuePreviewOut:
        status, names = await service.queue_preview(document_id)
        fix_at = await fixer(document_id)
        return QueuePreviewOut(
            components=len(status), not_in_queue=not_in_queue(status, names, fix_at)
        )

    @router.post(
        "/documents/{document_id}/queue",
        responses=_ERRORS,
        summary="Build the work queue of a TDD again from its ratified plans",
    )
    async def build_queue(document_id: UUID) -> QueueOut:
        if deps.tickets is not None:
            deps.tickets.check_rebuild(document_id)  # 409 while a ticket run goes
        return await queue_out(await deps.queue.build(document_id, deps.operator))

    @router.post(
        "/documents/{document_id}/queue/move",
        responses=_ERRORS,
        summary="Move a work order one wave earlier or later",
    )
    async def move_queue_entry(document_id: UUID, body: MoveIn) -> QueueOut:
        return await queue_out(
            await deps.queue.move(document_id, body.plan_id, body.work_order, body.direction)
        )

    @router.post(
        "/documents/{document_id}/queue/tier",
        responses=_ERRORS,
        summary="Set the tier of a work order",
    )
    async def set_queue_tier(document_id: UUID, body: TierIn) -> QueueOut:
        if deps.development is not None and await deps.development.has_run(
            document_id, body.plan_id, body.work_order
        ):
            raise DevelopmentRefused("The run has started")
        return await queue_out(
            await deps.queue.set_tier(document_id, body.plan_id, body.work_order, body.tier)
        )

    @router.get("/documents/{document_id}", responses=_ERRORS, summary="One document in full")
    async def get_document(document_id: UUID) -> DocumentDetail:
        view = await service.document_view(document_id)
        doc = view.document

        def markdown(content: object) -> str:
            return render_markdown(
                deps.declaration, doc.title, StoredContent.model_validate(content)
            )

        replies: dict[UUID, list[str]] = {}
        authors: dict[UUID, list[str]] = {}
        by_owner: set[UUID] = set()
        for message in await service.thread_messages(document_id):
            replies.setdefault(message.thread_id, []).append(message.body)
            authors.setdefault(message.thread_id, []).append(message.author)
            if message.author.startswith("human:"):
                by_owner.add(message.thread_id)
        gate = await service.gate(document_id)
        runs = await service.runs_for(document_id)
        rev, live = view.latest_revision, view.live_proposal
        where = {} if rev is None else _block_sections(deps.declaration, rev.content)
        # The gate's own rule (`_gate`): under the latest revision's declaration, every rating
        # whose effect is not "none" gates ("acknowledge" gates like "refuse").
        rules = deps.declaration if rev is None else load_declaration(rev.declaration_version)
        gating = gating_ratings(rules)
        rank = {r.id: n for n, r in enumerate(deps.declaration.ratings)}
        child_type = deps.service.child_type(doc.doc_type)
        # the children of `child_type` only: a TDD's components table leaves out its
        # integration plan
        children = [
            c
            for c in await service.children_of(document_id)
            if child_type is None or c.doc_type == child_type.id
        ]
        threads = await service.threads(document_id)
        # only an open example can still be answered; the reads of the text are cached
        current = {
            t.id
            for t in threads
            if t.example is not None and t.state == "open" and await service.example_current(t)
        }
        # A routed item comes from a descendant: a child, or deeper (research.md §18).
        origins = {c.id: c.title for c in children}
        for t in threads:
            if t.origin_document_id is not None and t.origin_document_id not in origins:
                view_of = await service.document_view(t.origin_document_id)
                origins[t.origin_document_id] = view_of.document.title
        try:
            # Refuses a type without a child type, and a latest revision not ratified.
            await service.extract_base(document_id)
            ratified = True
        except ValueError:
            ratified = False
        idle = not (runs and runs[0].state == "running")
        item_section = None if child_type is None else service.item_section(child_type)
        can_extract = ratified and not children and idle
        can_start = (
            child_type is not None
            and child_type.created_from == "parent"
            and await service.latest_ratified(document_id)
            and idle
        )
        describable = any(
            s.id == DESCRIBE_SECTION for s in deps.declaration.document_type(doc.doc_type).sections
        )
        sources = deps.coordinator.runner.source_names if describable else []
        choice = choice_section(deps.declaration.document_type(doc.doc_type))
        structured = {} if rev is None else StoredContent.model_validate(rev.content).structured
        can_options = (
            choice is not None
            and choice.choice is not None
            and rev is not None
            and idle
            and all(
                item.get(choice.choice.field) != choice.choice.chosen
                for item in structured.get(choice.id, ())
            )
        )
        doc_type = deps.declaration.document_type(doc.doc_type)
        plan_orders = work_order_section(doc_type) or integration_work_order_section(doc_type)
        stored = None if rev is None else StoredContent.model_validate(rev.content)
        # a first draft is possible while the document holds at most its research (a PRD,
        # research.md §16); the owner's skip before any revision is a run (`creation_skip`)
        first = live is None and (stored is None or only_research(stored))
        skipped = rev is None and await service.research.creation_skip(document_id) is not None
        # the options, or a PRD's first draft, wait for the research or the owner's skip
        # (research.md §4.5, §16); only a document whose next step is open waits
        research_wait = (
            research_waits(doc_type, stored, threads)
            if can_options or (first and not skipped)
            else None
        )
        can_options = can_options and research_wait is None
        can_draft = idle and first and research_wait is None
        researchable = idle and can_research(doc_type, doc.state)
        subjects = next(
            (
                f.values
                for s in doc_type.sections
                if s.id == RESEARCH_SECTION and s.item is not None
                for f in s.item.fields
                if f.name == "subject"
            ),
            (),
        )
        has_claims = {c.get("subject") for c in structured.get(RESEARCH_SECTION, ())}
        parent_type = (
            None
            if doc.parent_id is None
            else (await service.document_view(doc.parent_id)).document.doc_type
        )
        waiting_views = [
            s for s in await service.suggestions(document_id) if s.row.state == "waiting"
        ]
        return DocumentDetail(
            document=_document_out(deps.declaration, doc),
            state=doc.state,
            revision=None
            if rev is None
            else RevisionOut(seq=rev.seq, markdown=markdown(rev.content)),
            suggestion=None
            if live is None
            else SuggestionOut(id=live.id, markdown=markdown(live.content)),
            sections=[] if rev is None else _sections(deps.declaration, rev.content),
            suggestions=[
                SuggestionViewOut(
                    id=s.row.id,
                    reason=s.row.reason,
                    out_of_date=s.out_of_date,
                    changes_markdown=_changes_markdown(
                        deps.declaration,
                        doc.doc_type,
                        s.row.changes,
                        None if rev is None else StoredContent.model_validate(rev.content),
                    ),
                )
                for s in waiting_views
            ],
            items=[
                _item_out(
                    t,
                    where.get(t.block_id, (0, None))[1],
                    replies.get(t.id, []),
                    doc.doc_type,
                    None if t.origin_document_id is None else origins[t.origin_document_id],
                    t.id in by_owner,
                    authors.get(t.id, []),
                    gating,
                    current,
                )
                # Open items first; then by section, in the declaration's order (a block
                # that is gone last); then by rating, in the declaration's order.
                for t in sorted(
                    threads,
                    key=lambda t: (
                        t.state != "open",
                        where.get(t.block_id, (math.inf, None))[0],
                        rank.get(t.severity or "", len(rank)),
                    ),
                )
            ],
            gate=GateOut(
                can_ratify=gate.can_ratify,
                reasons=list(gate.reasons),
                not_checked=list(gate.not_checked),
            ),
            run=_run_out(runs[0]) if runs else None,
            parent_id=doc.parent_id,
            children=[
                ChildOut(id=c.id, title=c.title, state=c.state, item=c.component) for c in children
            ],
            can_extract=can_extract,
            parent_type=parent_type,
            child_type=None if child_type is None else child_type.id,
            can_start_child=can_start and item_section is None and not children,
            child_item_section=None if item_section is None else item_section.id,
            can_start_items=can_start and item_section is not None,
            unclaimed=await service.unclaimed(document_id),
            sources=sources,
            describable=describable,
            can_describe=bool(sources) and idle,
            can_research=researchable,
            can_skip_research=researchable
            and not skipped
            and any(s not in has_claims for s in subjects),
            can_draft=can_draft,
            research_wait=research_wait,
            can_options=can_options,
            can_design=rev is not None and idle and can_design(doc_type, structured),
            can_design_details=rev is not None
            and idle
            and can_design_details(doc_type, structured),
            can_low_level_design=rev is not None
            and idle
            and not structured.get("integration-scenarios")
            and can_low_level_design(service, doc_type),
            can_plan=rev is not None
            and idle
            and plan_orders is not None
            and not structured.get(plan_orders.id)
            # a run's plan is a suggestion: while it waits, the work orders are still empty
            and not waiting_views
            # an integration plan asks the owner nothing: an open item does not hold it
            and not (work_order_section(doc_type) is not None and plan_waits(threads)),
            can_record_decisions=idle
            and await deps.coordinator.runner.can_record_decisions(document_id),
            decisions_notice=await service.decisions_notice(document_id),
            coverage=[
                CoverageOut(
                    target_id=c.target_id,
                    target_text=_item_text(c.target_fields),
                    claimed_by=list(c.claimed_by),
                    section=c.section,
                )
                for c in await service.coverage(document_id)
            ],
            parent_passages=_passages(deps.declaration, await service.parent_content(document_id)),
            item_places={
                k: ItemPlaceOut(document_id=d, block_id=b)
                for k, (d, b) in (await service.ancestor_item_places(document_id)).items()
            },
            parent_notice=await service.parent_notice(document_id),
            evidence_summary=_evidence_summary(
                await service.evidence.latest_evidence_checks(document_id)
            ),
            owner_brief=None
            if (brief := await service.owner_brief(document_id)) is None
            else OwnerBriefOut.model_validate({**brief[1], "revision_seq": brief[0]}),
            # only the `assisted` mode asks the owner: an older check is no dialog (ask)
            research_check=None
            if deps.coordinator.runner.research_skip != "assisted"
            or (check := await service.research.research_check(document_id)) is None
            else ResearchCheckOut.model_validate(check, from_attributes=True),
            examples_failed=_examples_failed(runs),
            needs=await plan_needs(doc) if doc.doc_type == "plan" else None,
            integration=None
            if (iwo := integration_work_order_section(doc_type)) is None or doc.parent_id is None
            else await integration_out(doc.parent_id, structured.get(iwo.id, ())),
        )

    @router.post(
        "/documents/{document_id}/suggestion/accept",
        responses=_SAVE_ERRORS,
        summary="Accept the suggestion as the next revision",
    )
    async def accept(document_id: UUID, body: AcceptIn) -> Accepted:
        await refuse_while_running(document_id)
        latest = (await service.document_view(document_id)).latest_revision
        revision = await service.save(
            document_id,
            base_seq=None if latest is None else latest.seq,
            proposal_id=body.suggestion_id,
            actor=deps.operator,
        )
        return Accepted(revision_seq=revision.seq)

    @router.post(
        "/documents/{document_id}/suggestion/reject",
        status_code=204,
        responses=_ERRORS,
        summary="Reject the suggestion with a reason",
    )
    async def reject(document_id: UUID, body: RejectIn) -> Response:
        await refuse_while_running(document_id)
        await service.reject_proposal(document_id, body.reason, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/draft",
        status_code=202,
        responses=_ERRORS,
        summary="Start the first draft again",
    )
    async def draft(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_prd_draft(document_id)))

    @router.put(
        "/documents/{document_id}/blocks/{block_id}",
        responses=_SAVE_ERRORS,
        summary="Save the operator's edit of one block as the next revision",
    )
    async def edit_block(document_id: UUID, block_id: str, body: BlockEditIn) -> Accepted:
        await refuse_while_running(document_id)
        revision = await service.save(
            document_id,
            base_seq=body.base_seq,
            proposal_id=None,
            edits=[BlockEdit(block_id=block_id, markdown=body.markdown, fields=body.fields)],
            actor=deps.operator,
        )
        return Accepted(revision_seq=revision.seq)

    @router.post(
        "/documents/{document_id}/extract",
        status_code=202,
        responses=_ERRORS,
        summary="Start the extraction of the PRD's FRD",
    )
    async def extract(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_extract(document_id, deps.operator)))

    @router.post(
        "/documents/{document_id}/child",
        status_code=201,
        responses=_ERRORS,
        summary="Start the ratified document's child (the FRD's TDD; a TDD's low-level TDD"
        " for the item in the body)",
    )
    async def start_child(document_id: UUID, body: StartChildIn | None = None) -> DocumentSummary:
        doc = await service.start_child(
            document_id, deps.operator, None if body is None else body.item
        )
        # the `rule` and `assisted` modes: a new TDD's research step starts with the check
        return _summary(doc, await deps.coordinator.start_research_step(doc.id))

    @router.post(
        "/documents/{document_id}/describe",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that describes the current architecture from the chosen sources",
    )
    async def describe(document_id: UUID, body: DescribeIn) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_describe(document_id, body.sources)))

    @router.post(
        "/documents/{document_id}/research",
        status_code=202,
        responses=_ERRORS,
        summary="Start a research run: one session for each subject; code stores the claims",
    )
    async def research(document_id: UUID, body: ResearchIn) -> Started:
        run = await deps.coordinator.start_research(document_id, body.sources, body.subjects)
        return Started(run=_run_out(run))

    @router.post(
        "/documents/{document_id}/research/skip",
        status_code=204,
        responses=_ERRORS,
        summary="Skip the research of each subject that has none, with the owner's reason",
    )
    async def skip_research(document_id: UUID, body: ReasonIn) -> Response:
        await service.research.skip_research(document_id, body.reason, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/research/choice",
        status_code=202,
        response_model=Started,
        responses={**_ERRORS, 204: {"description": "No subject runs: the skip is recorded"}},
        summary="The owner's choice after the research check (`assisted` mode): research the"
        " ticked subjects, skip the others",
    )
    async def choose_research(document_id: UUID, body: ResearchChoiceIn) -> Started | Response:
        run = await deps.coordinator.choose_research(
            document_id, body.subjects, body.sources, body.reason, deps.operator
        )
        return Response(status_code=204) if run is None else Started(run=_run_out(run))

    @router.post(
        "/documents/{document_id}/options",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that proposes the solution options",
    )
    async def options(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_options(document_id)))

    @router.post(
        "/documents/{document_id}/design",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that drafts the design",
    )
    async def design(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_design(document_id)))

    @router.post(
        "/documents/{document_id}/design-details",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that drafts the design details",
    )
    async def design_details(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_design_details(document_id)))

    @router.post(
        "/documents/{document_id}/low-level-design",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that drafts the design of one item of the parent",
    )
    async def low_level_design(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_low_level_design(document_id)))

    @router.post(
        "/documents/{document_id}/plan",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that writes the plan: the work orders of the parent's design",
    )
    async def plan(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_plan(document_id)))

    @router.post(
        "/documents/{document_id}/integration-plan",
        status_code=202,
        responses=_ERRORS,
        summary="Start the TDD's integration plan (made when it has none) and its plan run",
    )
    async def integration_plan(document_id: UUID) -> Started:
        if (await service.document_view(document_id)).document.doc_type != "tdd":
            raise ValueError("not a TDD")
        async with deps.coordinator.use() as runner:
            run = await runner.start_integration_plan(document_id, deps.operator)
        return Started(run=_run_out(run))

    @router.post(
        "/documents/{document_id}/system-review",
        status_code=202,
        responses=_ERRORS,
        summary="Start the review of all plans of the TDD, on its integration plan",
    )
    async def system_review(document_id: UUID) -> Started:
        if (await service.document_view(document_id)).document.doc_type != "tdd":
            raise ValueError("not a TDD")
        return Started(run=_run_out(await deps.coordinator.start_system_review(document_id)))

    def _sweep() -> DecisionSweep:
        if deps.sweep is None:
            raise HTTPException(409, "Binnacle is absent")
        return deps.sweep

    @router.post(
        "/documents/{document_id}/decisions",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that drafts the Binnacle records of the ratified decisions",
    )
    async def record_decisions(document_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            run = await runner.start_decisions(document_id)
        if run is None:
            raise HTTPException(409, "Nothing left to record")
        return Started(run=_run_out(run))

    @router.get(
        "/documents/{document_id}/decisions",
        summary="The document's decisions in Binnacle",
    )
    async def decisions(document_id: UUID) -> list[DecisionOut]:
        if deps.sweep is None:
            return []
        return [DecisionOut(**vars(d)) for d in await deps.sweep.listing(document_id)]

    @router.post(
        "/decisions/{decision_id}/decline",
        status_code=204,
        responses=_ERRORS,
        summary="Decline a decision with a reason",
    )
    async def decline_decision(decision_id: UUID, body: DeclineIn) -> Response:
        try:
            await _sweep().decline(decision_id, deps.operator, body.reason)
        except DomainOpen as e:
            raise domain_first(e) from e
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/features/{feature_id}/details",
        status_code=202,
        responses=_ERRORS,
        summary="Start a run that drafts one feature's details",
    )
    async def draft_details(document_id: UUID, feature_id: str) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_details(document_id, feature_id)))

    @router.post(
        "/documents/{document_id}/sections/{section_id}/items",
        status_code=201,
        responses=_SAVE_ERRORS,
        summary="Add one item by hand as the next revision",
    )
    async def add_item(document_id: UUID, section_id: str, body: NewItemIn) -> Accepted:
        await refuse_while_running(document_id)
        revision = await service.add_item(
            document_id, section_id, body.fields, base_seq=body.base_seq, actor=deps.operator
        )
        return Accepted(revision_seq=revision.seq)

    @router.post(
        "/suggestions/{suggestion_id}/accept",
        responses=_SAVE_ERRORS,
        summary="Accept a suggestion as the next revision",
    )
    async def accept_suggestion(suggestion_id: UUID) -> Accepted:
        revision = await service.accept_suggestion(suggestion_id, deps.operator)
        try:
            await deps.coordinator.review_after_fix(suggestion_id)  # consistency-pass §4.4
        except RunInProgress:  # the owner presses Review later
            pass
        except Exception:  # noqa: BLE001 -- the accept is saved; a failed follow-up is only logged
            _log.exception("The review after the fix did not start for %s", suggestion_id)
        return Accepted(revision_seq=revision.seq)

    @router.post(
        "/suggestions/{suggestion_id}/reject",
        status_code=204,
        responses=_ERRORS,
        summary="Reject a suggestion with a reason",
    )
    async def reject_suggestion(suggestion_id: UUID, body: ReasonIn) -> Response:
        await service.reject_suggestion(suggestion_id, body.reason, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/revise",
        status_code=202,
        responses=_ERRORS,
        summary="Start a revise run with the operator's note",
    )
    async def revise(document_id: UUID, body: ReviseIn) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_revise(document_id, body.note)))

    @router.post(
        "/documents/{document_id}/review",
        status_code=202,
        responses=_ERRORS,
        summary="Request the agent's review and start it",
    )
    async def review(document_id: UUID, body: ReviewIn | None = None) -> Started:
        await refuse_while_running(document_id)
        await service.request_review(
            document_id, deps.operator, full=body is not None and body.full
        )
        return Started(run=_run_out(await deps.coordinator.start_review(document_id)))

    @router.post(
        "/items/{item_id}/accept", status_code=204, responses=_ERRORS, summary="Accept an item"
    )
    async def accept_item(item_id: UUID, body: AcceptItemIn | None = None) -> Response:
        await service.accept_item(item_id, deps.operator, None if body is None else body.calls)
        return Response(status_code=204)

    @router.post(
        "/items/{item_id}/reject",
        status_code=204,
        responses=_ERRORS,
        summary="Reject an item with a reason",
    )
    async def reject_item(item_id: UUID, body: RejectItemIn) -> Response:
        await service.reject_item(
            item_id, body.reason, deps.operator, fix_in_child=body.fix_in_child
        )
        return Response(status_code=204)

    @router.post(
        "/items/{item_id}/defer",
        status_code=204,
        responses=_ERRORS,
        summary="Defer an item with a reason",
    )
    async def defer_item(item_id: UUID, body: ReasonIn) -> Response:
        await service.defer_item(item_id, body.reason, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/items/{item_id}/overrule",
        status_code=204,
        responses=_ERRORS,
        summary="Overrule a reopened item with a reason",
    )
    async def overrule_item(item_id: UUID, body: ReasonIn) -> Response:
        await service.overrule_item(item_id, body.reason, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/items/{item_id}/suggest",
        status_code=202,
        responses=_ERRORS,
        summary="Start a revise run that turns the operator's answer on an item into a suggestion",
    )
    async def suggest_from_answer(item_id: UUID) -> Started:
        async with deps.coordinator.use() as runner:
            return Started(run=_run_out(await runner.start_answer(item_id)))

    @router.post(
        "/items/{item_id}/reply", status_code=204, responses=_ERRORS, summary="Reply on an item"
    )
    async def reply_item(item_id: UUID, body: ReplyIn) -> Response:
        await service.reply(item_id, body.body, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/blocks/{block_id}/comments",
        status_code=201,
        responses=_ERRORS,
        summary="Start a comment thread on a block",
    )
    async def add_comment(document_id: UUID, block_id: str, body: CommentIn) -> ItemOut:
        thread = await service.comment(document_id, block_id, body.body, deps.operator)
        view = await service.document_view(document_id)
        latest = view.latest_revision
        where = {} if latest is None else _block_sections(deps.declaration, latest.content)
        return _item_out(
            thread,
            where.get(thread.block_id, (0, None))[1],
            [body.body],
            view.document.doc_type,
            owner_replied=True,  # the operator wrote the comment
            reply_authors=[deps.operator.as_str()],
        )

    @router.post(
        "/items/{item_id}/close", status_code=204, responses=_ERRORS, summary="Close a comment"
    )
    async def close_item(item_id: UUID) -> Response:
        await service.close_comment(item_id, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/ratify",
        responses=_ERRORS,
        summary="Ratify the latest revision",
    )
    async def ratify(document_id: UUID, body: RatifyIn) -> Ratified:
        row = await service.ratify(document_id, revision_seq=body.revision_seq, actor=deps.operator)
        deps.coordinator.appraise(document_id)
        # The ratification stands whatever the run does; "Record the decisions" retries.
        try:
            if deps.placement is not None:  # the run reads the system and modules that it makes
                await deps.placement.first_try(document_id)
            async with deps.coordinator.use() as runner:
                run = await runner.start_decisions(document_id)
        except Exception:  # noqa: BLE001 -- the ratification stands whatever the run does
            _log.warning("The decisions run did not start for %s", document_id, exc_info=True)
            run = None
        return Ratified(ratification_id=row.id, decisions_run_id=None if run is None else run.id)

    return router
