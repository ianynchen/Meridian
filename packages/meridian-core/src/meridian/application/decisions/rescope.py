"""The change of what a promoted decision applies to: a new record that replaces the old one."""

from collections.abc import Sequence
from uuid import UUID

from binnacle_core import Actor, Binnacle, Ref

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import BadPromotion, NotInForce
from meridian.application.sweep import MODULE_KIND, SYSTEM_KIND, copy_in


def is_subject(r: Ref) -> bool:
    return r.role == "subject" and r.kind in (SYSTEM_KIND, MODULE_KIND)


class ScopeChanger:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog

    async def change(
        self, decision_id: UUID, systems: Sequence[UUID], modules: Sequence[UUID], actor: Actor
    ) -> UUID:
        """The id of the new long-term decision, which replaces `decision_id`. One
        `record_long_term` call. LookupError, NotInForce, BadPromotion."""
        found = await self._binnacle.get_many([decision_id])
        if not found:
            raise LookupError(f"No decision {decision_id}")
        old = found[0]
        if (old.tier, old.status) != ("long_term", "current"):
            raise NotInForce(decision_id)
        await self._catalog.require(systems, modules)
        subjects = [
            *(Ref(role="subject", kind=SYSTEM_KIND, identifier=str(i)) for i in systems),
            *(Ref(role="subject", kind=MODULE_KIND, identifier=str(i)) for i in modules),
        ]
        if {(r.kind, r.identifier) for r in subjects} == {
            (r.kind, r.identifier) for r in old.refs if is_subject(r)
        }:
            raise BadPromotion("The decision applies to this now.")
        refs = [*(r for r in old.refs if not is_subject(r)), *subjects]
        new = copy_in(old, old.domain).model_copy(
            update={"refs": refs, "supersedes": [old.decision_id]}
        )
        return (await self._binnacle.record_long_term(new, actor)).decision_id
