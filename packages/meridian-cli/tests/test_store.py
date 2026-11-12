"""`open_store`: the one place the command builds its Binnacle client.

Opening must do no I/O, so a dry run, a usage error or a missing extra never reaches the
network; and the real embedder adapter must satisfy Binnacle's `Embedder` by shape alone
(meridian-integrations does not import binnacle_core), which `BinnacleConfig` checks.
"""

import pytest
from binnacle_core import Binnacle

from meridian.adapters.cli import store
from meridian.adapters.cli.store import open_store
from meridian.adapters.integrations.embedding import EMBEDDING_DIM, SentenceTransformerEmbedder

UNREACHABLE = "postgresql://localhost:1/none"


def test_open_store_does_no_io(embedder: object) -> None:
    """Port 1 has no server: returning at all proves nothing connected."""
    assert isinstance(open_store(UNREACHABLE, embedder=embedder), Binnacle)  # type: ignore[arg-type]


def test_open_store_accepts_the_real_adapter_class() -> None:
    def load() -> object:
        return lambda texts: [[0.0] * EMBEDDING_DIM for _ in texts]

    open_store(UNREACHABLE, embedder=SentenceTransformerEmbedder(load=load))  # type: ignore[arg-type]


def test_open_store_keeps_a_falsy_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only `None` means "make the bge-m3 adapter": an embedder that happens to be falsy
    (an empty-looking object) is the caller's choice, not a request for the real model."""

    class Falsy:
        def __bool__(self) -> bool:
            return False

        async def embed(self, texts: list[str]) -> list[list[float]]:
            return [[0.0] * EMBEDDING_DIM for _ in texts]

    def real_adapter() -> None:
        raise AssertionError("the bge-m3 adapter must not be made")

    monkeypatch.setattr(store, "SentenceTransformerEmbedder", real_adapter)
    open_store(UNREACHABLE, embedder=Falsy())  # type: ignore[arg-type]
