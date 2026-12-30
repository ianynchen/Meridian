"""Which components an integration work order needs, so which repo it has, and the rules that keep
the tests of one repo apart
(docs/superpowers/specs/2026-12-30-one-repo-integration-orders-design.md, sections 1 and 3). Pure.

`check_repos` is for the repair loop of a plan run only: Ratify does not read it, because the
repos in Systems can change later.

- `integration-order-mixes-repos`: the scenarios of a work order are not all in the same one repo,
  and not all in more than one repo;
- `integration-order-needs-other-repos`: a work order of one repo depends on one of more repos;
- `integration-checks-more-repos`: the components are in more than one repo, and `checks` has a
  command.
"""

from collections.abc import Mapping

from meridian.application.docmodel.dependencies import Content
from meridian.application.docmodel.integration import (
    integration_work_order_section,
    system_scenarios_id,
)
from meridian.application.docmodel.work_orders import refs, usable_checks, with_ids
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent


def order_components(declaration: Declaration, plan: Content) -> dict[str, tuple[str, ...]]:
    """Each integration work order of `plan` -> the components of the scenarios in its
    `proof`, no repeats; `{}` under a declaration without an integration plan."""
    for doc_type in declaration.document_types:
        section = integration_work_order_section(doc_type)
        scenarios_id = system_scenarios_id(doc_type)
        if section is None or scenarios_id is None:
            continue
        scenarios = with_ids(plan.get(scenarios_id, ()))
        return {
            order_id: tuple(
                dict.fromkeys(
                    component
                    for proof in refs(order, "proof")
                    for component in refs(scenarios.get(proof, {}), "components")
                )
            )
            for order_id, order in with_ids(plan.get(section.id, ())).items()
        }
    return {}


def check_repos(
    declaration: Declaration, plan: DocumentContent, repos: Mapping[str, str]
) -> list[DocFinding]:
    """The findings of the three rules. `repos`: component id -> repo name, only the known ones; a
    scenario with a component that is not in it is left out of the rules on work orders. `[]` for
    a document that is not an integration plan."""
    doc_type = declaration.document_type(plan.document_type)
    section, scenarios_id = integration_work_order_section(doc_type), system_scenarios_id(doc_type)
    if section is None or scenarios_id is None:
        return []
    orders = with_ids(plan.structured.get(section.id, ()))
    scenarios = {
        scenario_id: sorted({repos[c] for c in components})
        for scenario_id, item in with_ids(plan.structured.get(scenarios_id, ())).items()
        if (components := refs(item, "components")) and repos.keys() >= set(components)
    }
    findings = []
    needs: dict[str, list[str]] = {}  # a work order -> the repos of its scenarios
    for order_id, order in orders.items():
        proof = {s: scenarios[s] for s in refs(order, "proof") if s in scenarios}
        needs[order_id] = sorted({repo for names in proof.values() for repo in names})
        one_repo = [names for names in proof.values() if len(names) == 1]
        if not one_repo or len(needs[order_id]) == 1:
            continue
        spans = len(one_repo) < len(proof)
        what = "in one repo and scenarios in more repos" if spans else "in different repos"
        said = "; ".join(f"{s}: {', '.join(names)}" for s, names in proof.items())
        findings.append(
            DocFinding(
                code="integration-order-mixes-repos", section=section.id, item=order_id,
                field="proof",
                message=f"{order_id} proves scenarios {what} ({said}): make a work order for each"
                f" {'kind' if spans else 'repo'}",
            )
        )  # fmt: skip
    findings += [
        DocFinding(
            code="integration-order-needs-other-repos", section=section.id, item=order_id,
            field="depends_on",
            message=f"{order_id} needs only the repo {needs[order_id][0]}, and it depends on"
            f" {other}, which needs more repos ({', '.join(needs[other])}): a person builds"
            f" {other}, so remove it from depends_on",
        )
        for order_id, order in orders.items()
        if len(needs[order_id]) == 1
        for other in refs(order, "depends_on")
        if len(needs.get(other, ())) > 1
    ]  # fmt: skip
    return findings + _checks(declaration, plan, sorted(set(repos.values())))


def _checks(declaration: Declaration, plan: DocumentContent, repos: list[str]) -> list[DocFinding]:
    """`integration-checks-more-repos`: the summary is the section whose item has `checks`."""
    return [
        DocFinding(
            code="integration-checks-more-repos", section=section.id, item=None, field="checks",
            message=f"the components are in more than one repo ({', '.join(repos)}), and Meridian"
            ' runs checks in the clone of one repo: write the one line "not given" in checks',
        )
        for section in declaration.document_type(plan.document_type).sections
        if len(repos) > 1 and section.item and "checks" in {f.name for f in section.item.fields}
        for summary in plan.structured.get(section.id, ())
        if isinstance(summary, Mapping) and usable_checks(summary)
    ]  # fmt: skip
