"""Ports the application layer depends on; adapters implement them."""

from collections.abc import Iterable
from typing import Protocol

from meridian.domain.registry import Source


class RecordSource(Protocol):
    """Where decision-record text comes from. The filesystem adapter is the first."""

    def discover(self, source: Source) -> Iterable[tuple[str, str]]:
        """Yield `(origin, text)` for every record file of `source`."""
        ...

    def read_bytes(self, origin: str) -> bytes:
        """Return the bytes on disk of the record file `origin`, as yielded by `discover`.

        `discover` decodes and normalises text; this does not. Raises `ValueError` when
        `origin` lies outside the source's root, and `OSError` when it cannot be read.
        """
        ...

    def siblings_with_decisions(self) -> Iterable[str]:
        """Yield names of sibling repos with a top-level `docs/decisions` or `docs/adr`."""
        ...


class EmbedderError(RuntimeError):
    """The embedder could not produce valid vectors.

    Raised when the embedding library is absent, the model cannot be loaded, or
    the model returns the wrong number of vectors or a vector of the wrong
    length. Callers catch this one type; nothing wider.
    """
