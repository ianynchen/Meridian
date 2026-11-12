"""The bge-m3 embedder adapter, tested with a fake model.

No test imports `sentence_transformers` or loads a model: the `embeddings`
extra is not installed in CI and the real model is about 2.3 GB. `load_model`,
the only function that touches the library, is proven by the first real run.
What matters here is the adapter's own contract: the model loads once and
lazily, a wrong answer from the model is an `EmbedderError` rather than bad
data in the store, and a missing library names the command that fixes it.
"""

from collections.abc import Callable

import pytest

from meridian.adapters.integrations import embedding
from meridian.adapters.integrations.embedding import (
    EMBEDDING_DIM,
    SentenceTransformerEmbedder,
)
from meridian.application.ports import EmbedderError

type Encode = Callable[[list[str]], list[list[float]]]


class _Loader:
    """A fake `load` that counts its calls and returns the given encode function."""

    def __init__(self, encode: Encode) -> None:
        self.calls = 0
        self._encode = encode

    def __call__(self) -> Encode:
        self.calls += 1
        return self._encode


def _length_vectors(texts: list[str]) -> list[list[float]]:
    return [[float(len(text))] + [0.0] * (EMBEDDING_DIM - 1) for text in texts]


async def test_embed_returns_one_vector_for_each_text_in_order() -> None:
    embedder = SentenceTransformerEmbedder(_Loader(_length_vectors))

    vectors = await embedder.embed(["a", "abc", "ab"])

    assert [v[0] for v in vectors] == [1.0, 3.0, 2.0]
    assert all(len(v) == EMBEDDING_DIM for v in vectors)


async def test_model_loads_on_the_first_embed_only() -> None:
    loader = _Loader(_length_vectors)
    embedder = SentenceTransformerEmbedder(loader)
    assert loader.calls == 0

    await embedder.embed(["a"])
    await embedder.embed(["b"])

    assert loader.calls == 1


async def test_wrong_vector_length_is_an_embedder_error() -> None:
    embedder = SentenceTransformerEmbedder(_Loader(lambda texts: [[0.0] * 768 for _ in texts]))

    with pytest.raises(EmbedderError):
        await embedder.embed(["a"])


async def test_wrong_vector_count_is_an_embedder_error() -> None:
    embedder = SentenceTransformerEmbedder(_Loader(lambda texts: _length_vectors(texts)[:1]))

    with pytest.raises(EmbedderError):
        await embedder.embed(["a", "b"])


async def test_load_failure_is_an_embedder_error() -> None:
    cause = OSError("no network")

    def failing_load() -> Encode:
        raise cause

    embedder = SentenceTransformerEmbedder(failing_load)

    with pytest.raises(EmbedderError, match="BAAI/bge-m3") as excinfo:
        await embedder.embed(["a"])
    assert excinfo.value.__cause__ is cause


def test_missing_library_names_the_install_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embedding, "find_spec", lambda name: None)

    with pytest.raises(EmbedderError, match="uv sync --all-packages --extra embeddings"):
        SentenceTransformerEmbedder()
