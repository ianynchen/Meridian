"""The promotion of a waiting decision: scope, domain and relation in one Binnacle call."""

from dataclasses import replace
from uuid import UUID

from binnacle_core import Actor, Binnacle, DeclaredPartialReplacement, Ref

from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import BadPromotion, Promotion
from meridian.application.ports import DecisionDomains
from meridian.application.subjects import MODULE_KIND, SYSTEM_KIND
from meridian.application.sweep import DomainOpen, copy_in


class Promoter:
    def __init__(
        self,
        binnacle: Binnacle,
        domains: DecisionDomains,
        catalog: ScopeCatalog,
        awaiting: AwaitingDesign,
    ) -> None:
        self._binnacle = binnacle
        self._domains = domains
        self._catalog = catalog
        self._awaiting = awaiting

    async def promote(self, decision_id: UUID, promotion: Promotion, actor: Actor) -> UUID:
        """The id of the long-term decision. One `promote_refined` call; Binnacle's refusals
        (`InvalidTransition`, `AuthorityViolation`, ...) pass through."""
        found = await self._binnacle.get_many([decision_id])
        if found and await self._awaiting.waits(found[0]):
            raise BadPromotion("This decision waits for a design.")
        part = None if promotion.part is None else promotion.part.strip()
        promotion = replace(promotion, part=part)
        await self._check(promotion)
        target = (await self._domains.targets([decision_id])).get(decision_id)
        if target is not None and target.open:
            raise DomainOpen(target.proposed)
        if not found:  # after the domain check: an open domain proposal answers first
            raise LookupError(f"No decision {decision_id}")
        source = found[0]
        refs = [
            *source.refs,
            *(Ref(role="subject", kind=SYSTEM_KIND, identifier=str(i)) for i in promotion.systems),
            *(Ref(role="subject", kind=MODULE_KIND, identifier=str(i)) for i in promotion.modules),
        ]
        links: dict[str, object] = {}
        if promotion.target is not None:
            match promotion.relation:
                case "replaces":
                    links = {"supersedes": [promotion.target]}
                case "supplements":
                    links = {"supplements": [promotion.target]}
                case "partially_replaces":
                    links = {
                        "partially_supersedes": [
                            DeclaredPartialReplacement(
                                target=promotion.target, part=promotion.part or ""
                            )
                        ]
                    }
        refined = copy_in(source, promotion.domain).model_copy(update={"refs": refs, **links})
        return (await self._binnacle.promote_refined([decision_id], refined, actor)).decision_id

    async def _check(self, p: Promotion) -> None:
        await self._catalog.require(p.systems, p.modules)
        if p.relation != "new" and p.target is None:
            raise BadPromotion("Name the decision that this one replaces or supplements.")
        if p.relation == "new" and p.target is not None:
            raise BadPromotion("A new decision has no target.")
        if p.relation == "partially_replaces" and not p.part:
            raise BadPromotion("Name the part that this decision replaces.")
        if p.relation != "partially_replaces" and p.part is not None:
            raise BadPromotion("Only a partial replacement has a part.")
