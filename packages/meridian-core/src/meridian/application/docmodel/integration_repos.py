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
    components_field,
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
        field = components_field(declaration, doc_type, scenarios_id)
        assert field is not None  # each scenario names its components
        scenarios = with_ids(plan.get(scenarios_id, ()))
        return {
            order_id: tuple(
                dict.fromkeys(
                    component
                    for proof in refs(order, "proof")
                    for component in refs(scenarios.get(proof, {}), field)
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
    field = components_field(declaration, doc_type, scenarios_id)
    assert field is not None
    orders = with_ids(plan.structured.get(section.id, ()))
    scenarios = {
        scenario_id: sorted({repos[c] for c in components})
        for scenario_id, item in with_ids(plan.structured.get(scenarios_id, ())).items()
        if (components := refs(item, field)) and repos.keys() >= set(components)
    }
    findings = []
    one_repo: dict[str, str] = {}  # a work order whose scenarios all need the same one repo
    more_repos: dict[str, list[str]] = {}  # one whose known scenarios each need more repos
    for order_id, order in orders.items():
        proof = {s: scenarios[s] for s in refs(order, "proof") if s in scenarios}
        needs = sorted({repo for names in proof.values() for repo in names})
        single = {names[0] for names in proof.values() if len(names) == 1}
        spans = any(len(names) > 1 for names in proof.values())
        if not single:
            if spans:
                more_repos[order_id] = needs
            continue
        if len(needs) == 1:
            if proof.keys() == set(refs(order, "proof")):  # else a repo is not known
                one_repo[order_id] = needs[0]
            continue
        what = "in one repo and scenarios in more repos" if spans else "in different repos"
        said = "; ".join(f"{s}: {', '.join(names)}" for s, names in proof.items())
        split = "each repo" if len(single) > 1 else "each kind"
        if spans and len(single) > 1:
            split += ", and one for the scenarios that need more repos"
        findings.append(
            DocFinding(
                code="integration-order-mixes-repos", section=section.id, item=order_id,
                field="proof",
                message=f"{order_id} proves scenarios {what} ({said}): make a work order for"
                f" {split}",
            )
        )  # fmt: skip
    findings += [
        DocFinding(
            code="integration-order-needs-other-repos", section=section.id, item=order_id,
            field="depends_on",
            message=f"{order_id} needs only the repo {repo}, and it depends on {other}, which"
            f" needs more repos ({', '.join(more_repos[other])}): a person builds {other}, so"
            " remove it from depends_on",
        )
        for order_id, repo in one_repo.items()
        for other in refs(orders[order_id], "depends_on")
        if other in more_repos  # a mixed one is not: after its split the dependency can stay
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
