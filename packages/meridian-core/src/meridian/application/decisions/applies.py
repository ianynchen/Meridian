"""What a person declares with a decision: what it applies to, and who reads it (MERIDIAN-239)."""

from dataclasses import dataclass
from uuid import UUID

from binnacle_core import Decision, Ref

from meridian.application.subjects import (
    BOTH,
    EVERYTHING_KIND,
    MODULE_KIND,
    SYSTEM_KIND,
    WORK_KIND,
    Work,
    is_everything,
    is_subject,
    readers_of,
)


@dataclass(frozen=True)
class Applies:
    """What a decision applies to, and who reads it."""

    systems: frozenset[UUID] = frozenset()
    modules: frozenset[UUID] = frozenset()
    everything: bool = False
    readers: frozenset[Work] = BOTH

    @classmethod
    def of(cls, d: Decision) -> "Applies":
        def ids(kind: str) -> frozenset[UUID]:
            return frozenset(UUID(r.identifier) for r in d.refs if is_subject(r) and r.kind == kind)

        return cls(
            ids(SYSTEM_KIND), ids(MODULE_KIND), any(map(is_everything, d.refs)), readers_of(d)
        )

    def refs(self) -> list[Ref]:
        """Its references in a decision, in one order. Both readers: no `work` reference."""
        named = [
            *([(EVERYTHING_KIND, EVERYTHING_KIND)] if self.everything else []),
            *((SYSTEM_KIND, str(i)) for i in sorted(self.systems)),
            *((MODULE_KIND, str(i)) for i in sorted(self.modules)),
            *((WORK_KIND, w) for w in sorted(self.readers) if self.readers != BOTH),
        ]
        return [Ref(role="subject", kind=kind, identifier=i) for kind, i in named]
