"""Which components an integration work order needs, so which repo it has
(docs/superpowers/specs/2026-12-30-one-repo-integration-orders-design.md, section 1). Pure."""

from meridian.application.docmodel.dependencies import Content
from meridian.application.docmodel.integration import (
    integration_work_order_section,
    system_scenarios_id,
)
from meridian.application.docmodel.work_orders import refs, with_ids
from meridian.domain.docmodel import Declaration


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
