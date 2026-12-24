"""The embedder adapter: BAAI/bge-m3 through sentence-transformers.

The library is the optional `embeddings` extra, so this module imports it only
inside `load_model`, and only when a model is first needed. The adapter
satisfies `binnacle_core.Embedder` by shape; this package does not depend on
`binnacle_core`, so it is not imported here.

Vectors are not normalised: Binnacle compares with cosine distance. bge-m3
needs no query prefix. The model runs on the CPU so every machine takes the
same code path, and loading and encoding run in worker threads so they never
block the event loop.
"""

import asyncio
from collections.abc import Callable
from importlib.util import find_spec
from typing import Final

from meridian.application.ports import EmbedderError

MODEL_NAME: Final = "BAAI/bge-m3"
MODEL_REVISION: Final = "5617a9f61b028005a4858fdac845db406aefb181"
EMBEDDING_DIM: Final = 1024
INSTALL_COMMAND: Final = "uv sync --all-packages --extra embeddings"

type Encode = Callable[[list[str]], list[list[float]]]


def load_model(after_import: Callable[[], None] = lambda: None) -> Encode:
    """Load the pinned model on the CPU and return its encode function.

    The only function that imports `sentence_transformers`; it is not unit
    tested because a test would download the model (about 2.3 GB).

    Args:
        after_import: Called between the import of the library and the load of the model.

    Returns:
        A function mapping texts to one vector of plain floats per text.

    Raises:
        ImportError: the `embeddings` extra is not installed.
        OSError: the model files cannot be fetched or read.
    """
    from sentence_transformers import SentenceTransformer

    after_import()
    model = SentenceTransformer(MODEL_NAME, revision=MODEL_REVISION, device="cpu")

    def encode(texts: list[str]) -> list[list[float]]:
        return [[float(x) for x in row] for row in model.encode(texts, show_progress_bar=False)]

    return encode


class SentenceTransformerEmbedder:
    """Embeds texts with bge-m3; the model loads on the first `embed` call."""

    def __init__(self, load: Callable[[], Encode] | None = None) -> None:
        """Prepare the embedder without loading anything.

        Args:
            load: Makes the encode function. Defaults to `load_model`; tests
                pass a fake. With a `load` argument the library is not checked.

        Raises:
            EmbedderError: `load` is None and `sentence_transformers` is not
                installed; the message names the install command.
        """
        if load is None:
            if find_spec("sentence_transformers") is None:
                raise EmbedderError(
                    f"sentence-transformers is not installed; run `{INSTALL_COMMAND}`"
                )
            load = load_model
        self._load = load
        self._encode: Encode | None = None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one `EMBEDDING_DIM`-number vector for each text, in order.

        Args:
            texts: The texts to embed.

        Raises:
            EmbedderError: the model cannot be loaded (cause chained), or it
                returns a wrong number of vectors or a vector of wrong length.
        """
        if self._encode is None:
            try:
                self._encode = await asyncio.to_thread(self._load)
            except (ImportError, OSError) as exc:
                raise EmbedderError(
                    f"could not load {MODEL_NAME} at revision {MODEL_REVISION}: {exc}"
                ) from exc
        vectors = await asyncio.to_thread(self._encode, texts)
        if len(vectors) != len(texts):
            raise EmbedderError(
                f"{MODEL_NAME} returned {len(vectors)} vectors for {len(texts)} texts"
            )
        for vector in vectors:
            if len(vector) != EMBEDDING_DIM:
                raise EmbedderError(
                    f"{MODEL_NAME} returned a vector of {len(vector)} numbers, expected {EMBEDDING_DIM}"
                )
        return vectors
