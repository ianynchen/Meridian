"""The page of one decision, with its relations (MERIDIAN-232)."""

from uuid import UUID

from binnacle_core import Binnacle, Decision, DecisionNotFound

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import (
    DecisionPage,
    Discarded,
    Relation,
    RelationName,
    state_of,
)
from meridian.application.decisions.refs import applies_of, document_of, readers_view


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
        me = d.decision_id
        # Direct relations only: `predecessors` and `successors` are recursive chains.
        replaces = [k.to_id for k in h.links if k.from_id == me and k.kind == "SUPERSEDES"]
        replaced_by = [k.from_id for k in h.links if k.to_id == me and k.kind == "SUPERSEDES"]
        out_part = {
            k.to_id: k.part for k in h.links if k.from_id == me and k.kind == "PARTIALLY_SUPERSEDES"
        }
        out_ids = d.supplements
        named = {
            t.decision_id: t
            for t in await self._binnacle.get_many([*replaces, *replaced_by, *out_part, *out_ids])
        }
        entries = {e.id: e for e in await self._catalog.all()}

        def rel(name: RelationName, t: Decision, part: str | None = None) -> Relation:
            return Relation(
                name,
                t.decision_id,
                t.outcome,
                applies_of(t, entries),
                readers_view(t),
                state_of(t),
                part,
            )

        relations = (
            *(rel("replaces", named[i]) for i in replaces if i in named),
            *(rel("replaced_by", named[i]) for i in replaced_by if i in named),
            *(rel("replaces_in_part", named[i], p) for i, p in out_part.items() if i in named),
            *(rel("replaced_in_part_by", r.decision, r.part) for r in h.partial_replacers),
            *(rel("supplements", named[i]) for i in out_ids if i in named),
            *(rel("supplemented_by", t) for t in h.supplements),
        )
        gone = next((t for t in h.transitions if t.action == "retired"), None)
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
            readers=readers_view(d),
            document_id=document_of(d),
            document=str(d.metadata.get("document", "")),
            item=str(d.metadata.get("item", "")),
            relations=relations,
            discarded=Discarded(gone.at, gone.reason or "") if gone else None,
        )
