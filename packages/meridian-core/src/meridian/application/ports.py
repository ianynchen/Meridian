"""Ports the application layer depends on; adapters implement them."""

from collections.abc import Iterable
from typing import Protocol

from meridian.domain.registry import Source


class RecordSource(Protocol):
    """Where decision-record text comes from. The filesystem adapter is the first."""

    def discover(self, source: Source) -> Iterable[tuple[str, str]]:
        """Yield `(origin, text)` for every record file of `source`."""
        ...

    def siblings_with_decisions(self, fleet_root: str) -> Iterable[str]:
        """Yield names of sibling repos with a top-level `docs/decisions` or `docs/adr`."""
        ...
