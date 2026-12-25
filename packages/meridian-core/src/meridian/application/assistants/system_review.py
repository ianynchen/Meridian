"""The review of all plans' run (docs/superpowers/specs/2026-12-07-all-plans-review-design.md,
"The run"): the parts of its start rule after the integration plan's own, the prompt built
by code (`review_input`), the session with its repair turn, and the end of the run.

At the end the run stores its findings on their home documents (`store_system_review`).
While another run works on a home document the store refuses; the run then waits, polling,
within its time cap, and stores. A document that changed while the run worked fails it, and
nothing is stored. A verb module: it uses `sessions` and nothing after it.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import partial
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import ReadBudget, fit, size_for
from meridian.application.assistants.engine import AgentSession
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.prompts import (
    _json,
    review_repair_prompt,
    review_retry_prompt,
    system_review_prompt,
)
from meridian.application.assistants.sessions import _built, _Sessions, _Sources, _Verb
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import SYSTEM_REVIEW_VERB, AuthoringService, SourcesChanged
from meridian.application.authoring.render import OUTLINE_CHARS
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.docmodel.integration import integration_work_order_section
from meridian.application.docmodel.queue import QueueCycle
from meridian.application.docmodel.schema import system_review_schema
from meridian.application.docmodel.system_review import Dependency, ReviewInput, review_input
from meridian.application.docmodel.work_orders import Item
from meridian.application.identity import agent
from meridian.application.ports import DocumentRow, RunInProgress, RunRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, ReviewItem, type_name

logger = logging.getLogger(__name__)

#: How often the end of the run looks again while another run works on a home document.
POLL_SECONDS = 2.0
#: The run's reason when a document that it read has a newer revision at its end.
CHANGED = "A document changed while the review ran: review all plans again"
#: The start rule's reason while a suggestion of the integration plan waits (its own rule too).
WAITS = "The integration plan has a suggestion that waits on you: accept or reject it first"
#: What a prompt shows of an item: not its identity or provenance.
_NOT_TEXT = ("block_id", "authored_by")


class _SystemReviewRuns:
    """The review of all plans: an object that the runner holds. It keeps no state of a run."""

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        sessions: _Sessions,
        settings: RunnerSettings,
        decisions: RunDecisions | None = None,
    ) -> None:
        self._service = service
        self._declaration = declaration
        self._sessions = sessions
        self._settings = settings
        self._decisions = decisions
        self._verb = _built(
            lambda: _Verb(
                "",  # the first prompt holds the task and its rules
                system_review_schema(declaration),
                review_retry_prompt,
                review_repair_prompt,
            )
        )

    async def _documents(self, tdd_id: UUID) -> dict[UUID, DocumentRow]:
        """The documents that the review reads (`review_sources`): the TDD, each low-level TDD
        and plan, and the integration plan."""
        return {
            doc: (await self._service.document_view(doc)).document
            for doc in await self._service.plan_review.review_sources(tdd_id)
        }

    async def refusal(self, tdd_id: UUID) -> str | None:
        """Rules 2 to 6 of the start rule, in order; the runner checks rule 1 first."""
        _, names = await self._service.queue_preview(tdd_id)
        docs = await self._documents(tdd_id)
        for doc in docs.values():
            if doc.doc_type == "low-level-tdd" and not await self._service.latest_ratified(doc.id):
                name = names.get(doc.component or "") or doc.title
                return f"The low-level TDD of the {name} has a draft after its ratification"
        plan = await self._service.integration_plan_of(tdd_id)
        if plan is None:
            return "Write the integration plan first"
        latest = (await self._service.document_view(plan.id)).latest_revision
        section = integration_work_order_section(self._declaration.document_type(plan.doc_type))
        stored = {} if latest is None else StoredContent.model_validate(latest.content).structured
        if section is None or not stored.get(section.id):
            return "The integration plan has no work order yet"
        if any(s.row.state == "waiting" for s in await self._service.suggestions(plan.id)):
            return WAITS
        for doc in docs.values():
            if any(r.state == "running" for r in await self._service.runs_for(doc.id)):
                return f"A run works on the {_named(doc, docs, names)}; wait for it to finish"
        status = await self._service.plan_review.system_review_status(plan.id)
        if status.current and status.failed is None:  # after a failed run the button is on
            return "Nothing changed since this review"
        return None

    async def _input(
        self, tdd_id: UUID, plan: DocumentRow
    ) -> tuple[ReviewInput, StoredContent, dict[str, StoredContent], dict[str, str]]:
        """The run's input and what it is built from. Raises `ValueError` (a cycle of the
        work orders' needs)."""
        view = await self._service.document_view(plan.id)
        assert view.latest_revision is not None  # the start rule: it has a work order
        integration = StoredContent.model_validate(view.latest_revision.content)
        ancestors = await self._service.ancestors(plan.id)
        parent = self._declaration.document_type(plan.doc_type).parent
        assert parent is not None  # an integration plan's parent is its TDD
        parts, names = await self._service.ratified_parts(tdd_id)
        try:
            review = review_input(
                self._declaration,
                ancestors[parent].structured,
                parts,
                integration.structured,
                names,
            )
        except QueueCycle as exc:
            raise ValueError(str(exc)) from exc
        return review, integration, ancestors, names

    async def counts(self, tdd_id: UUID) -> tuple[int, int]:
        """The dependencies and scenarios that a run would read now; zeros when the input
        cannot be built (no integration plan or work order, or a cycle)."""
        plan = await self._service.integration_plan_of(tdd_id)
        if plan is None or (await self._service.document_view(plan.id)).latest_revision is None:
            return 0, 0
        try:
            review = (await self._input(tdd_id, plan))[0]
        except ValueError:
            return 0, 0
        return len(review.dependencies), len(review.scenarios)

    async def prepare(self, tdd_id: UUID) -> tuple[RunRow, Callable[[], Awaitable[RunRow]]]:
        """Start the run on the integration plan, with what it read (`sources`), and return it
        with its work, not yet started. Raises `ValueError` (a cycle of the work orders'
        needs), `RunInProgress`."""
        plan = await self._service.integration_plan_of(tdd_id)
        assert plan is not None  # the start rule
        review, integration, ancestors, names = await self._input(tdd_id, plan)
        sources = await self._service.plan_review.review_sources(tdd_id)
        docs = await self._documents(tdd_id)
        labels = {doc_id: _named(doc, docs, names) for doc_id, doc in docs.items()}
        others = []
        for doc_id in sources:
            if doc_id not in (plan.id, tdd_id):
                content = (await self._service.document_view(doc_id)).latest_revision
                assert content is not None  # a source has a revision
                others.append((labels[doc_id], StoredContent.model_validate(content.content)))
        items = ItemReads(
            self._declaration,
            plan.title,
            integration,
            ancestors,
            ReadBudget(
                size_for(
                    self._settings.limits,
                    SYSTEM_REVIEW_VERB,
                    "read_chars",
                    self._settings.read_chars,
                )
            ),
            others,
        )
        run = await self._service.start_run(
            plan.id,
            SYSTEM_REVIEW_VERB,
            sources[plan.id],
            sources={
                "documents": {str(doc): str(revision) for doc, revision in sources.items()},
                "dependencies": len(review.dependencies),
                "scenarios": len(review.scenarios),
            },
        )
        return run, partial(self.run, run, tdd_id, review, names, labels, items)

    async def run(
        self,
        run: RunRow,
        tdd_id: UUID,
        review: ReviewInput,
        names: Mapping[str, str],
        labels: Mapping[UUID, str],
        items: ItemReads,
    ) -> RunRow:
        """The run's work: the session with its repair turns (an unknown id, or an id that two
        documents hold, comes back to the agent), then the store, after the wait for another
        run on a home document."""
        loop = asyncio.get_running_loop()
        start = loop.time()
        held: list[tuple[list[tuple[str, ReviewItem]], int, dict[str, object], RunInProgress]] = []

        async def first_prompt() -> tuple[str, _Verb]:
            return await self._prompt(run, tdd_id, review, names, labels), self._verb

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> None:
            found = output["findings"]
            assert isinstance(found, list)  # the schema's shape
            findings = [(str(f["item"]), _review_item(f)) for f in found]
            if (busy := await self._store(run, findings, attempt, usage)) is not None:
                held.append((findings, attempt, usage, busy))  # stored after the session ends

        done = await self._sessions.attempts(run, first_prompt, submit, _Sources(None, items=items))
        if not held:
            return done
        findings, attempt, usage, first = held[0]
        busy: RunInProgress | None = first
        cap = limits_for(self._settings.limits, SYSTEM_REVIEW_VERB).time_cap_seconds
        try:
            while busy is not None:
                if cap is not None and loop.time() - start >= cap:
                    return await self._sessions.fail(run, str(busy), attempt, usage)
                await asyncio.sleep(POLL_SECONDS)
                busy = await self._store(run, findings, attempt, usage)
        except Exception as exc:  # noqa: BLE001 - as `attempts`: any error fails the run
            return await self._sessions.fail(
                run, f"{type(exc).__name__}: {exc}", attempt, usage, exc
            )
        return await self._service.get_run(run.id)

    async def _store(
        self,
        run: RunRow,
        findings: Sequence[tuple[str, ReviewItem]],
        attempt: int,
        usage: dict[str, object],
    ) -> RunInProgress | None:
        """Store the findings and mark the run succeeded, or fail it with `CHANGED` when a
        document changed; the store's refusal while another run works on a home document.
        `ChecksFailed` goes back to the agent."""
        try:
            await self._service.plan_review.store_system_review(
                run.id, findings, agent(), attempts=attempt, usage=usage
            )
        except SourcesChanged:
            await self._sessions.fail(run, CHANGED, attempt, usage)
        except RunInProgress as busy:
            return busy
        return None

    async def _prompt(
        self,
        run: RunRow,
        tdd_id: UUID,
        review: ReviewInput,
        names: Mapping[str, str],
        labels: Mapping[UUID, str],
    ) -> str:
        """The first prompt; over `prompt_chars`, the item texts of the dependency blocks are
        outline lines, the first block first (as `_Sessions.fit_first`)."""
        orders = "\n".join(
            f"- {o.id} ({names.get(o.component) or o.component}, {_wave(o.wave)}): {o.title}."
            f" Goal: {o.goal}"
            for o in review.work_orders
        )
        scenarios = "\n\n".join(
            f"- {_text(s.scenario)}\n  Its key flows:\n"
            + "\n".join(f"  - {_text(flow)}" for flow in s.key_flows)
            for s in review.scenarios
        )
        findings = await self._earlier(run.document_id, tdd_id, labels)
        decisions = await self._in_force(tdd_id)
        rest = system_review_prompt(
            "", orders, scenarios or "There is no system scenario.", findings, decisions
        )
        texts, fits = fit(
            [
                *((_block(d, names, False), _block(d, names, True)) for d in review.dependencies),
                (rest, None),
            ],
            size_for(
                self._settings.limits,
                SYSTEM_REVIEW_VERB,
                "prompt_chars",
                self._settings.prompt_chars,
            ),
        )
        if not fits:  # known issue, as `fit_first`: the run goes on
            logger.warning("run %s: the first prompt is over the budget", run.id)
        return system_review_prompt(
            "\n\n".join(texts[:-1]) or "There is no dependency between components that code sees.",
            orders,
            scenarios or "There is no system scenario.",
            findings,
            decisions,
        )

    async def _in_force(self, tdd_id: UUID) -> str:
        """The promoted decisions of the TDD for plan work, one line each."""
        if self._decisions is None:
            return (
                "No decision store is configured, so the plans are not checked against decisions."
            )
        found = await self._decisions.for_plan_review(tdd_id)
        return "\n".join(decision_line(d) for d in found) or "No promoted decision applies."

    async def _earlier(self, plan_id: UUID, tdd_id: UUID, labels: Mapping[UUID, str]) -> str:
        """The earlier findings of this review, open and closed, as JSON: the item id (None
        when the item is gone), its document, the note, the state and the owner's reason."""
        threads = await self._service.plan_review.system_review_threads(plan_id)
        if not threads:
            return "There is no earlier finding."
        homes, _ = await self._service.plan_review.tdd_item_homes(tdd_id)
        ids = {home: item for item, home in homes.items()}
        notes = {
            m.thread_id: m.body
            for doc in dict.fromkeys(t.document_id for t in threads)
            for m in reversed(await self._service.thread_messages(doc))  # the first one wins
        }
        return _json(
            [
                {
                    "item": ids.get((t.document_id, UUID(t.block_id))),
                    "document": labels.get(t.document_id, str(t.document_id)),
                    "note": notes.get(t.id, ""),
                    "state": t.state,
                    "reason": t.state_reason,
                }
                for t in threads
            ]
        )


def _named(doc: DocumentRow, docs: Mapping[UUID, DocumentRow], names: Mapping[str, str]) -> str:
    """The document as "<component name> <type>" (a low-level TDD or a plan), else its type."""
    component = doc.component
    if component is None and doc.parent_id is not None and doc.parent_id in docs:
        component = docs[doc.parent_id].component  # a plan: its low-level TDD's component
    name = names.get(component or "")
    return f"{name} {type_name(doc.doc_type)}" if name else type_name(doc.doc_type)


def _review_item(finding: Mapping[str, object]) -> ReviewItem:
    """An output finding as a review item of kind `finding`; its `call` ends the note.
    `store_system_review` sets its section from the item's home."""
    note = str(finding["note"])
    if finding.get("call"):
        note += f"\n\nProposed change: {finding['call']}"
    return ReviewItem.model_validate(
        {
            "kind": "finding",
            "rating": finding["rating"],
            "class": finding["class"],
            "section": "",
            "item": finding["item"],
            "note": note,
            "session": finding.get("session"),
        }
    )


def _wave(wave: int | None) -> str:
    return "waits" if wave is None else f"wave {wave}"


def _text(item: Item) -> str:
    """An item as one line of JSON, without its identity and provenance."""
    return json.dumps({k: v for k, v in item.items() if k not in _NOT_TEXT}, ensure_ascii=False)


def _outline(item: Item) -> str:
    """An item as its id and the start of its text, for `read_items`."""
    text = " ".join(_text({k: v for k, v in item.items() if k != "id"}).split())
    return f"{item.get('id')}: {text[:OUTLINE_CHARS]}…"


def _block(dependency: Dependency, names: Mapping[str, str], short: bool) -> str:
    """One dependency as a block of the prompt; with `short` its items are outline lines."""
    d = dependency
    caller = names.get(d.caller) or d.caller
    provider = names.get(d.provider) or d.provider

    def listed(items: Sequence[Item]) -> str:
        return "\n".join(f"- {_outline(i) if short else _text(i)}" for i in items) or "- none"

    def waves(orders: Sequence[tuple[str, int | None]]) -> str:
        return ", ".join(f"{o} ({_wave(w)})" for o, w in orders) or "none"

    return "\n".join(
        [
            f"### {caller} uses {d.operation}, which {provider} builds",
            f"The operation in the TDD's contract: {_text(d.contract_operation) if d.contract_operation else 'none'}",
            f"{provider}'s contract details that name it:",
            listed(d.provider_details),
            f"{provider}'s flows that build it:",
            listed(d.provider_flows),
            f"{caller}'s contract details that name it:",
            listed(d.caller_details),
            f"{caller}'s flows that use it:",
            listed(d.caller_steps),
            f"{caller}'s work orders that need it: {waves(d.caller_work_orders)}",
            f"{provider}'s work orders that build it: {waves(d.provider_work_orders)}",
        ]
    )
