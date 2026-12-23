"""The change of what a promoted decision applies to and of who reads it: a new record that
replaces the old one."""

from uuid import UUID

from binnacle_core import Actor, Binnacle

from meridian.application.decisions.applies import Applies
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.declared import relation_links
from meridian.application.decisions.model import BadPromotion
from meridian.application.decisions.succession import in_force, succeed
from meridian.application.subjects import is_declared
from meridian.application.sweep import copy_in


class ScopeChanger:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog

    async def change(
        self,
        decision_id: UUID,
        applies: Applies,
        actor: Actor,
        domain: str | None = None,
    ) -> UUID:
        """The id of the new long-term decision, which replaces `decision_id`. One
        `record_long_term` call. LookupError, NotInForce, BadPromotion."""
        old = await in_force(self._binnacle, decision_id)
        await self._catalog.require(applies)
        target = domain or old.domain
        if target == old.domain and Applies.of(old) == applies:
            raise BadPromotion("The decision applies to this now.")
        refs = [*(r for r in old.refs if not is_declared(r)), *applies.refs()]
        new = copy_in(old, target).model_copy(
            update={"refs": refs, **relation_links("replaces", decision_id, None)}
        )
        return await succeed(self._binnacle, decision_id, new, actor)
