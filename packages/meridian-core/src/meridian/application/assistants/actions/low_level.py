"""The action `low-level-design` (docs/components/low-level-tdd.md): the rounds and the two design
phases of the low-level TDD of one component."""

import re
from collections.abc import Callable, Collection, Mapping, Sequence

from meridian.application.assistants.actions.base import RunContext, StartContext
from meridian.application.assistants.actions.content import (
    DELTA_SECTION,
    NFR_SECTION,
    PROVEN_ELSEWHERE,
    SCENARIOS_SECTION,
    SUMMARY_SECTION,
    Phase,
    phase_missing,
)
from meridian.application.assistants.actions.rounds import RoundAction
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.prompts import low_level_design_note
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import listed
from meridian.application.docmodel import flow_coverage
from meridian.domain.docmodel import DocFinding, DocumentType

#: The phases come from the content (design-evidence §3). Contracts (detail) and NFR Conformance
#: need items only for what the TDD gives the component (`component_missing`).
PHASES = {
    "low-level-round": Phase(may_change=("design-decisions",)),
    "low-level-design-1": Phase(
        may_change=(
            "design-decisions",
            "design-summary",
            "internal-structure",
            "data-model",
            "contract-details",
            "error-handling",
            "flows",
        ),
        must_have=("design-summary", "internal-structure", "error-handling", "flows"),
    ),
    "low-level-design-2": Phase(
        may_change=(
            "design-decisions",  # a new choice of the design is a decision, not a question
            "design-summary",  # `proven_elsewhere`: an AC that no scenario of this component proves
            "integration-scenarios",
            "nfr-conformance",
            "risks",
            "architecture-delta",
        ),
        must_have=("integration-scenarios", "risks", "architecture-delta"),
    ),
}


def can_low_level_design(service: AuthoringService, doc_type: DocumentType) -> bool:
    """Whether a `doc_type` document allows a low-level-design run: the type designs one
    item of its parent (`AuthoringService.item_section`). The revision and the run lock are
    the caller's."""
    return service.item_section(doc_type) is not None


def component_missing(
    key: str,
    doc_type: DocumentType,
    after: Mapping[str, Sequence[Mapping[str, object]]],
    component: Mapping[str, object],
    parent: Mapping[str, Sequence[Mapping[str, object]]],
    acs: Sequence[Mapping[str, object]] = (),
) -> list[DocFinding]:
    """`phase_missing` of the design phase `key`, with what the TDD (`parent`) gives its
    `component` (code `{key}-missing`). A TDD item names the `component` when its text holds the
    component's id or name as a whole word (the NFR Conformance `components` text). In design 2
    NFR Conformance needs an item when a TDD `nfr-conformance` entry names the component in
    `components`. In both phases: a Design Summary with an empty `realizes` when the TDD's
    `component` has `realizes`. In design 1 also: each TDD contract whose `parties` ref holds the
    component with no Contracts (detail) item, and each operation of such a contract that no
    Contracts (detail) `operations` value names (design-review-loop §2a), and `flow_coverage`
    (low-level-flows §3.3, with its own codes). In design 2 also (§7): each FR of Design Summary
    `realizes` with no `positive` or no `negative` scenario whose `requirements` name the FR or
    one of its ACs (`acs`, the FRD's Acceptance Criteria); each scenario with no `contracts` and
    no `errors` (`low-level-design-2-scenario`); and each TDD delta entry of the component (its
    `contract` has the component in `parties`, or its `subject` names the component) that no
    `parent_entry` takes up."""
    code = f"{key}-missing"
    names = [str(n) for n in (component.get("id"), component.get("name")) if n]
    party = re.compile("|".join(rf"\b{re.escape(n)}\b" for n in names), re.IGNORECASE)

    def named(items: Sequence[Mapping[str, object]], field: str) -> list[Mapping[str, object]]:
        return [i for i in items if names and party.search(str(i.get(field, "")))]

    phase = PHASES[key]
    if key == "low-level-design-2" and named(parent.get(NFR_SECTION, ()), "components"):
        phase = phase._replace(must_have=(*phase.must_have, NFR_SECTION))
    findings = phase_missing(key, phase, doc_type, after)
    ours = {
        str(c.get("id"))
        for c in parent.get("contracts", ())
        if component.get("id") in listed(c.get("parties"))
    }
    # In design 2 too: it can replace the Design Summary item (for `proven_elsewhere`), and
    # each coverage rule of the scenarios reads `realizes` from it.
    if (realizes := listed(component.get("realizes"))) and any(
        not item.get("realizes") for item in after.get(SUMMARY_SECTION, ())
    ):
        findings.append(
            DocFinding(
                code=code,
                section=SUMMARY_SECTION,
                item=None,
                field="realizes",
                message="name in realizes the REQs that the TDD's item of this component"
                f" realizes: {', '.join(map(str, realizes))}",
            )
        )
    if key == "low-level-design-2":
        return findings + _design_2_missing(after, parent, ours, named, acs)
    details = after.get("contract-details", ())
    detailed = {item.get("contract") for item in details}
    # an operation counts only in a detail of its own contract (fix ruling b)
    named_ops = {
        op
        for item in details
        for op in listed(item.get("operations"))
        if isinstance(op, str) and op.startswith(f"{item.get('contract')}.")
    }
    for contract in parent.get("contracts", ()):
        if contract.get("id") not in ours:
            continue
        if contract.get("id") not in detailed:
            findings.append(
                DocFinding(
                    code=code,
                    section="contract-details",
                    item=str(contract["id"]),
                    field=None,
                    message=f"add one Contracts (detail) item for {contract['id']}: its parties"
                    " name this component",
                )
            )
            continue
        findings += [
            DocFinding(
                code=code,
                section="contract-details",
                item=str(contract["id"]),
                field="operations",
                message=f"name {op} in the operations of a Contracts (detail) item",
            )
            for op in (
                f"{contract['id']}.{o.get('name')}"
                for o in listed(contract.get("operations"))
                if isinstance(o, Mapping)
            )
            if op not in named_ops
        ]
    # the Ratify gate's flow coverage, now (low-level-flows §3.3)
    return findings + flow_coverage(doc_type, after)


def _design_2_missing(
    after: Mapping[str, Sequence[Mapping[str, object]]],
    parent: Mapping[str, Sequence[Mapping[str, object]]],
    ours: Collection[str],
    named: Callable[[Sequence[Mapping[str, object]], str], list[Mapping[str, object]]],
    acs: Sequence[Mapping[str, object]],
) -> list[DocFinding]:
    """The design 2 rules of `component_missing` (design-review-loop §7): `ours` are the ids of
    the TDD contracts whose `parties` hold the component, `named` its name match."""
    code = "low-level-design-2-missing"
    fr_of = {str(a.get("id")): str(a.get("requirement")) for a in acs}
    scenarios = after.get(SCENARIOS_SECTION, ())
    # An FR whose every AC the document gives as proven elsewhere needs no scenario here.
    elsewhere = {
        str(entry.get("criterion"))
        for item in after.get(SUMMARY_SECTION, ())
        for entry in listed(item.get(PROVEN_ELSEWHERE))
        if isinstance(entry, Mapping)
    }
    exempt = {
        fr for fr in fr_of.values() if all(ac in elsewhere for ac, of in fr_of.items() if of == fr)
    }
    findings = [
        DocFinding(
            code=code,
            section=SCENARIOS_SECTION,
            item=fr,
            field="kind",
            message=f"add a {kind} Integration Scenario whose requirements name {fr}"
            " or one of its ACs",
        )
        for fr in dict.fromkeys(
            str(r) for item in after.get(SUMMARY_SECTION, ()) for r in listed(item.get("realizes"))
        )
        if fr not in exempt
        for kind in ("positive", "negative")
        if not any(
            s.get("kind") == kind
            and any(fr in (r, fr_of.get(str(r))) for r in listed(s.get("requirements")))
            for s in scenarios
        )
    ]
    findings += [
        DocFinding(
            code="low-level-design-2-scenario",
            section=SCENARIOS_SECTION,
            item=(ref := str(s.get("id") or s.get("label") or s.get("name"))),
            field=None,
            message=f"name a contract detail in contracts or an error item in errors of {ref}",
        )
        for s in scenarios
        if not listed(s.get("contracts")) and not listed(s.get("errors"))
    ]
    taken = {item.get("parent_entry") for item in after.get(DELTA_SECTION, ())}
    deltas = parent.get(DELTA_SECTION, ())
    mine = [d for d in deltas if d.get("contract") in ours] + named(deltas, "subject")
    findings += [
        DocFinding(
            code=code,
            section=DELTA_SECTION,
            item=entry,
            field="parent_entry",
            message=f"add one Architecture Delta item with parent_entry {entry}: the TDD entry"
            f" {entry} is of this component",
        )
        for entry in dict.fromkeys(str(d.get("id")) for d in mine)
        if entry not in taken
    ]
    return findings


async def _realizes_line(ctx: RunContext) -> list[str]:
    """The design 1 line that gives the `realizes` ids of the TDD's item of the component
    (design-review-loop §7), or none when that item realizes nothing."""
    component = ctx.document.component
    parent = await ctx.service.parent_content(ctx.run.document_id)
    item = next(
        (
            c
            for c in (parent.structured.get("components", ()) if parent else ())
            if c.get("id") == component
        ),
        {},
    )
    if not (ids := listed(item.get("realizes"))):
        return []
    line = f"The TDD's item {component} realizes: {', '.join(map(str, ids))}."
    return [f"\n\n{line} Copy these ids into Design Summary realizes."]


class _LowLevelDesign(RoundAction):
    async def refusal(self, start: StartContext) -> str | None:
        if not can_low_level_design(start.service, start.doc_type):
            return "Only a document that designs one item of its parent can draft this design"
        if start.structured.get(SCENARIOS_SECTION):
            title = start.doc_type.section(SCENARIOS_SECTION).title
            return f"{title} has an item; the design is drafted"
        return None

    def phase_key(self, phase: str) -> str:
        return "low-level-round" if phase == "rounds" else f"low-level-{phase}"

    async def opening_parts(self, ctx: RunContext) -> list[str]:
        parts = ["\n\n" + await ctx.parent_items(), *await super().opening_parts(ctx)]
        return parts + (await _realizes_line(ctx) if ctx.phase == "design-1" else [])

    async def missing(
        self, ctx: RunContext, key: str, after: Mapping[str, Sequence[Mapping[str, object]]]
    ) -> list[DocFinding]:
        """With the component and the contracts of the parent's latest ratified revision, and
        the FRD's Acceptance Criteria for the design 2 scenario rule."""
        ancestors = await ctx.service.ancestors(ctx.run.document_id)
        parent = next(iter(ancestors.values())).structured
        component = next(
            (c for c in parent.get("components", ()) if c.get("id") == ctx.document.component),
            {"id": ctx.document.component},
        )
        acs = frd.structured.get("acceptance-criteria", ()) if (frd := ancestors.get("frd")) else ()
        return component_missing(key, ctx.doc_type, after, component, parent, acs)


LOW_LEVEL_DESIGN = _LowLevelDesign(
    name="low-level-design",
    agent_type="designer",
    doing="running a design round",
    noun="design round",
    note=low_level_design_note,
    limits=Limits(tool_calls=150),
    form="design",
    web=True,
    phases=PHASES,
    one_suggestion_in_round=True,
    own_lane=True,
)
