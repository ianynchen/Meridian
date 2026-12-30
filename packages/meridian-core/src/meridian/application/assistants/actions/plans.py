"""The actions that write a plan: `plan` (docs/components/plan.md §4) and `plan-fix`, the fix of a
plan review's blocking findings (§5.5). Both run on a plan and on an integration plan; the rules of
the integration plan, which asks the owner nothing, are here too."""

import re
from collections.abc import Mapping, Sequence
from uuid import UUID

from meridian.application.assistants.actions.base import (
    Answer,
    RunContext,
    StartContext,
    Suggestion,
    WritingAction,
)
from meridian.application.assistants.actions.content import (
    PROVEN_ELSEWHERE,
    SCENARIOS_SECTION,
    SUMMARY_SECTION,
    calls_item,
    content_after,
)
from meridian.application.assistants.fix_loop import PENDING as FIX_PENDING
from meridian.application.assistants.prompts import _json, integration_plan_note, plan_note
from meridian.application.authoring import FIX_VERB, AuthoringService, ChecksFailed
from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    describe_checks,
    work_order_section,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.application.docmodel.dependencies import ComponentDocs, check_across_components
from meridian.application.docmodel.integration import (
    INTEGRATION_CODES,
    check_integration,
    integration_work_order_section,
    operation_builders,
)
from meridian.application.docmodel.integration_repos import check_repos
from meridian.application.docmodel.work_orders import rows
from meridian.application.identity import agent
from meridian.application.ports import ThreadRow
from meridian.domain.docmodel import Declaration, DocFinding

_CLARIFICATIONS = "clarifications"
#: The sections a run on a plan changes, besides the Plan Summary, its gate section.
_PLAN_SECTIONS = ("work-orders", _CLARIFICATIONS)
#: The type whose plan run asks the owner nothing (integration plan spec, "The run").
_INTEGRATION_PLAN = "integration-plan"
#: The sections a plan run (and its fix) on an integration plan changes, besides the
#: Integration Summary, its gate section.
_INTEGRATION_SECTIONS = ("system-scenarios", "integration-work-orders")
#: The checks of a plan run (plan §4, plan-clarifications §5): one suggestion; an output
#: with a suggestion, a question or a finding on the low-level TDD; an item on the plan is
#: a question item with its home. Code drops the suggestion of an output that asks.
_PLAN_ONE = DocFinding(
    code="plan-one",
    section=None,
    item=None,
    field=None,
    message="A plan run makes one suggestion: put the Plan Summary and every work order in it",
)
_PLAN_EMPTY = DocFinding(
    code="plan-empty",
    section=None,
    item=None,
    field=None,
    message="A plan run has no suggestion and no item: write the plan, ask your questions,"
    " or raise with parent_item the findings that say why the low-level TDD cannot be cut",
)
_PLAN_MIXED = DocFinding(
    code="plan-asks",
    section=None,
    item=None,
    field=None,
    message="An item on the plan is a question item: raise each gap as a question with its"
    ' Home line, or put it on the list "The agent\'s calls". Do not drop a gap to write the'
    " plan. Raise a fault of the design with parent_item",
)
#: The line of a plan question that proposes the home of its answer (plan-clarifications §3).
_HOME = re.compile(r"^[\s*_>`-]*Home:[\s*_`]*(design|plan)\b", re.IGNORECASE | re.MULTILINE)
_PLAN_ASKS = DocFinding(
    code="plan-asks",
    section=None,
    item=None,
    field=None,
    message="A plan-fix run raises no item on the plan: raise a missing fact as a finding on"
    " the low-level TDD with parent_item",
)
#: The one-suggestion check of a plan-fix run (plan §5.5), in its words.
_FIX_ONE_SUGGESTION = _PLAN_ONE.model_copy(
    update={"message": "A plan-fix run makes one suggestion: put every change in it"}
)
#: The result line of a plan run that asked.
_PLAN_WAITS = (
    "The plan is not written: the planner has questions. Answer and accept each question,"
    " and accept the list of the agent's calls. Then write the plan again."
)
#: The checks of a plan run on an integration plan: it asks the owner nothing, so an item on
#: the plan goes back; a question or a gap is a finding on the TDD.
_INTEGRATION_ASKS = _PLAN_ASKS.model_copy(
    update={
        "message": "An integration plan run asks the owner nothing and raises no item on the"
        " plan: raise a question, a gap or a fault of the design as a finding on the TDD with"
        " parent_item"
    }
)
_INTEGRATION_ONE = _PLAN_ONE.model_copy(
    update={
        "message": "An integration plan run makes one suggestion: put the Integration Summary,"
        " every system scenario and every integration work order in it"
    }
)
_INTEGRATION_EMPTY = _PLAN_EMPTY.model_copy(
    update={
        "message": "An integration plan run has no suggestion and no item: write the plan, or"
        " raise with parent_item the findings on the TDD that say why it cannot be written"
    }
)
#: The result line of an integration plan run that raised only findings on the TDD.
_INTEGRATION_NOT_WRITTEN = (
    "The integration plan is not written: the TDD lacks what a work order needs. The run"
    " raised its findings on the TDD. Close them there, then write the plan again."
)
#: The result line of a plan run that raised only findings on the low-level TDD.
_PLAN_NOT_WRITTEN = (
    "The plan is not written: the low-level TDD lacks what a work order needs. The run"
    " raised its findings on the low-level TDD. Close them there, then write the plan again."
)


def plan_waits(threads: Sequence[ThreadRow]) -> bool:
    """Whether a plan waits for its owner (plan-clarifications §5): a question item on it is
    open. The list "The agent's calls" is a question item, and Accept closes it."""
    return any(t.kind == "question" and t.state == "open" for t in threads)


async def suggestion_waits(service: AuthoringService, plan_id: UUID, name: str) -> str | None:
    """Why the plan `name` cannot start a run, or None: a suggestion of it waits on the
    owner (a run stores the plan as a suggestion, so its work orders are still empty)."""
    if any(s.row.state == "waiting" for s in await service.suggestions(plan_id)):
        return f"{name} has a suggestion that waits on you: accept or reject it first"
    return None


def _integration_input(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs],
    names: Mapping[str, str],
    repos: Mapping[str, str] | None,
) -> tuple[str, str]:
    """The input of an integration plan run: the work orders that build each operation of a
    key flow of `tdd` (`operation_builders`, one line each), and for each component of
    `parts` (the latest ratified ones, in the TDD's order) its `proven_elsewhere` entries,
    its integration scenarios that have `needs` and its ratified plan's work orders (JSON),
    with its repo from `repos` (None: no repo in the input)."""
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
            **({} if repos is None else {"repo": repos.get(part.component, "not known")}),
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


def _integration(ctx: RunContext) -> bool:
    return ctx.doc_type.id == _INTEGRATION_PLAN


async def _answers(ctx: RunContext) -> list[tuple[str, list[str]]]:
    """(ref, the texts of its messages, oldest first) of each question of the plan that
    the owner accepted, the list "The agent's calls" included. `ref` is the first 8
    characters of the item id."""
    messages = await ctx.service.thread_messages(ctx.run.document_id)
    return [
        (str(t.id)[:8], [f"{m.author}: {m.body}" for m in messages if m.thread_id == t.id])
        for t in await ctx.service.threads(ctx.run.document_id)
        if t.kind == "question" and t.state == "accepted"
    ]


async def _unrecorded(ctx: RunContext, suggestions: Sequence[Suggestion]) -> list[DocFinding]:
    """`plan-clarification-missing` for each accepted question of the plan that the
    plan's suggestion does not record: no new item of Clarifications has a label that
    starts with its ref (plan-clarifications §5). `[]` with no suggestion."""
    if not suggestions:
        return []
    labels = [
        str(item.get("label", ""))
        for _, changes in suggestions
        for c in changes
        if c.get("section") == _CLARIFICATIONS and isinstance(item := c.get("item"), Mapping)
    ]
    return [
        DocFinding(
            code="plan-clarification-missing",
            section=_CLARIFICATIONS,
            item=None,
            field=None,
            message=f"the owner accepted the question {ref}: write its answer as an item"
            f" of Clarifications whose label starts with {ref}",
        )
        for ref, _ in await _answers(ctx)
        if not any(label.startswith(ref) for label in labels)
    ]


async def _gaps(ctx: RunContext, suggestions: Sequence[Suggestion]) -> list[DocFinding]:
    """The coverage gaps of a plan run's suggestion (plan §5.1): the `COMPLETENESS_CODES`
    findings of the content after it, the ancestors' included (a flow or a scenario in
    no work order, a module or a data entity in no work order), and a cycle with the work
    orders of other plans, one the plan had before included. On an integration plan, also
    each failure of I4 to I8 (`check_integration`, on the ratified parts of its TDD). A
    save does not read them (a save refuses only a new failure), so without this only the
    Ratify gate would, after the run. On an integration plan also the rules on repos
    (`check_repos`), which only this reads. `[]` with no suggestion."""
    if not suggestions:
        return []
    changes = [c for _, cs in suggestions for c in cs]
    after = content_after(ctx.declaration, ctx.stored, changes)[0].as_document_content()
    doc = ctx.document
    ancestors = await ctx.service.ancestors(doc.id)
    repos: list[DocFinding] = []
    if _integration(ctx) and doc.parent_id is not None:
        if ctx.component_repos is not None:
            repos = check_repos(ctx.declaration, after, await ctx.component_repos(doc.parent_id))
        parts, names = await ctx.service.ratified_parts(doc.parent_id)
    else:
        parts, names = await ctx.service.parts_for(doc.id), {}
    return (
        [
            f
            for f in check_document(ctx.declaration, after)
            + check_against_parent(ctx.declaration, after, ancestors)
            if f.code in COMPLETENESS_CODES
        ]
        + check_across_components(ctx.declaration, after, ancestors, parts)
        + check_integration(ctx.declaration, after, ancestors, parts, names)
        + repos
    )


class _PlanAction(WritingAction):
    """What `plan` and `plan-fix` have in common: the sections and the coverage gaps."""

    def sections(self, ctx: RunContext) -> tuple[str, ...]:
        return _INTEGRATION_SECTIONS if _integration(ctx) else _PLAN_SECTIONS

    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        return await super().check(ctx, answer) + await _gaps(ctx, answer.suggestions)


class _Plan(_PlanAction):
    async def refusal(self, start: StartContext) -> str | None:
        """A plan waits for its owner; an integration plan asks the owner nothing, and its
        start rule holds it."""
        service, doc, doc_type = start.service, start.document, start.doc_type
        orders = work_order_section(doc_type)
        integration_orders = integration_work_order_section(doc_type)
        if orders is not None and plan_waits(await service.threads(doc.id)):
            return (
                "The plan has open questions: answer and accept each one, and accept the"
                " list of the agent's calls"
            )
        if (
            integration_orders is not None
            and doc.parent_id is not None
            and (reason := await start.integration_refusal(doc.parent_id))
        ):
            return reason
        section = orders or integration_orders
        if section is None:
            return "Only a plan can be planned"
        if start.structured.get(section.id):
            return f"{section.title} has an item; the plan is drafted"
        # after the drafted check: on a drafted plan, accepting its suggestion would not help
        return None if orders is None else await suggestion_waits(service, doc.id, "The plan")

    async def start_note(self, start: StartContext) -> str:
        """The note has the checks and the routed items; on an integration plan also the
        ratified parts of its TDD."""
        service, doc, doc_type = start.service, start.document, start.doc_type
        checks = "\n".join(f"- {line}" for line in describe_checks(start.declaration, doc_type.id))
        items = await start.routed_items()
        if integration_work_order_section(doc_type) is None or doc.parent_id is None:
            return plan_note(checks, items)
        assert doc_type.parent is not None  # an integration plan's parent is its TDD
        tdd = (await service.ancestors(doc.id))[doc_type.parent].structured
        parts, names = await service.ratified_parts(doc.parent_id)
        repos = (
            None if start.component_repos is None else await start.component_repos(doc.parent_id)
        )
        table, inputs = _integration_input(start.declaration, tdd, parts, names, repos)
        return integration_plan_note(checks, table, inputs, items)

    async def prompt_parts(self, ctx: RunContext, groups: list[str]) -> list[str]:
        if _integration(ctx) or not (answers := await _answers(ctx)):
            return groups
        return [
            *groups,
            "\n\nAnswered questions, with the list of your calls that the owner kept"
            " (write each answer and each kept call as an item of Clarifications; the"
            " label of the item starts with the ref):\n"
            + "\n".join(f"- {ref}:\n  " + "\n  ".join(texts) for ref, texts in answers),
        ]

    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        """It drops the suggestion of an answer that asks, and sets `answer.calls`."""
        integration = _integration(ctx)
        if len(answer.suggestions) > 1:
            raise ChecksFailed([_INTEGRATION_ONE if integration else _PLAN_ONE])
        found: list[DocFinding] = []
        if not answer.suggestions and not answer.items:
            found.append(_INTEGRATION_EMPTY if integration else _PLAN_EMPTY)
        local = [item for item in answer.items if item.parent_item is None]
        if integration:  # no owner question on this type
            found += [_INTEGRATION_ASKS] if local else []
        else:
            answer.calls = calls_item(answer.items)
            if any(i.kind != "question" for i in local):
                found.append(_PLAN_MIXED)
            elif local:
                # An output that asks: the plan is written after the answers. A
                # refusal made the planner drop its questions (trial, 2026-12-01).
                answer.suggestions = []
            found += [
                DocFinding(
                    code="plan-home",
                    section=i.section,
                    item=i.item,
                    field="note",
                    message="end the question with the line `Home: design` (the"
                    " answer matters to another component, an operator or a later"
                    " plan) or `Home: plan` (it matters only to the coder). Keep the"
                    " question: do not drop it to write the plan",
                )
                for i in local
                if i.kind == "question" and i is not answer.calls and not _HOME.search(i.note)
            ]
            found += await _unrecorded(ctx, answer.suggestions)
        return found + await super().check(ctx, answer)

    async def save(
        self, ctx: RunContext, answer: Answer, attempt: int, usage: dict[str, object]
    ) -> object:
        """With the list "The agent's calls" it is stored as a round: the store marks the list."""
        if answer.calls is not None:
            usage["result"] = _PLAN_WAITS
            return await ctx.service.submit_round(
                ctx.run.document_id,
                answer.suggestions,
                answer.items,
                [],
                [],
                agent(),
                run_id=ctx.run.id,
                attempts=attempt,
                usage=usage,
                calls=answer.calls,
            )
        if not answer.suggestions:  # the page must say why (plan §4)
            waits = any(i.parent_item is None for i in answer.items)
            usage["result"] = (
                _INTEGRATION_NOT_WRITTEN
                if _integration(ctx)
                else _PLAN_WAITS
                if waits
                else _PLAN_NOT_WRITTEN
            )
        return await super().save(ctx, answer, attempt, usage)


class _PlanFix(_PlanAction):
    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        """An empty answer is no finding: a fix can find no fault."""
        if len(answer.suggestions) > 1:
            raise ChecksFailed([_FIX_ONE_SUGGESTION])
        local = any(item.parent_item is None for item in answer.items)
        return ([_PLAN_ASKS] if local else []) + await super().check(ctx, answer)

    async def save(
        self, ctx: RunContext, answer: Answer, attempt: int, usage: dict[str, object]
    ) -> object:
        if answer.suggestions:  # the loop applies it and reviews
            usage[FIX_PENDING] = {"state": "running"}
        else:
            usage["result"] = "The fix run changed nothing."
        return await super().save(ctx, answer, attempt, usage)


#: The codes of the save's findings that `_gaps` names, each of them.
_GAP_CODES = frozenset({"work-order-cycle-across", *INTEGRATION_CODES})

PLAN = _Plan(
    name="plan",
    agent_type="designer",
    doing="writing the plan",
    noun="plan run",
    gap_codes=_GAP_CODES,
)
PLAN_FIX = _PlanFix(
    name=FIX_VERB,
    agent_type="editor",
    doing="fixing the blocking findings of the review",
    noun="fix run",
    gap_codes=_GAP_CODES,
)
