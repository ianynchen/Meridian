"""The page of one decision, with its relations (MERIDIAN-232)."""

from uuid import UUID

from binnacle_core import Binnacle, Decision, DecisionNotFound

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import DecisionPage, Relation, RelationName, state_of
from meridian.application.decisions.refs import applies_of, document_of


class DecisionPages:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog

    async def of(self, decision_id: UUID) -> DecisionPage:
        """`LookupError`: no such decision."""
        try:
            h = await self._binnacle.history(decision_id)
        except DecisionNotFound as e:
            raise LookupError(f"No decision {decision_id}") from e
        d = h.decision
        out_ids = d.supplements
        out_part = {
            k.to_id: k.part
            for k in h.links
            if k.from_id == d.decision_id and k.kind == "PARTIALLY_SUPERSEDES"
        }
        named = {t.decision_id: t for t in await self._binnacle.get_many([*out_ids, *out_part])}
        entries = {e.id: e for e in await self._catalog.all()}

        def rel(name: RelationName, t: Decision, part: str | None = None) -> Relation:
            return Relation(
                name, t.decision_id, t.outcome, applies_of(t, entries), state_of(t), part
            )

        relations = (
            *(rel("replaces", t) for t in h.predecessors),
            *(rel("replaced_by", t) for t in h.successors),
            *(rel("replaces_in_part", named[i], p) for i, p in out_part.items() if i in named),
            *(rel("replaced_in_part_by", r.decision, r.part) for r in h.partial_replacers),
            *(rel("supplements", named[i]) for i in out_ids if i in named),
            *(rel("supplemented_by", t) for t in h.supplements),
        )
        return DecisionPage(
            decision_id=d.decision_id,
            outcome=d.outcome,
            scenario=d.scenario,
            reasoning=d.reasoning,
            options=tuple((o.option, o.why_rejected) for o in d.options_considered),
            consequences=d.consequences,
            domain=d.domain,
            state=state_of(d),
            in_force=d.tier == "long_term" and d.status == "current",
            recorded_at=d.recorded_at,
            applies=applies_of(d, entries),
            document_id=document_of(d),
            document=str(d.metadata.get("document", "")),
            item=str(d.metadata.get("item", "")),
            relations=relations,
        )
