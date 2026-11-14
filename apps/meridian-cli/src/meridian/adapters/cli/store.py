"""The command's Binnacle client: the one place the CLI configures the store.

The store's vectors have the pinned model's width (`EMBEDDING_DIM`); a schema made with
another width is refused by `migrate()` (`EmbeddingDimensionMismatch`), never repaired.
"""

import binnacle_core

from meridian.adapters.integrations.embedding import EMBEDDING_DIM, SentenceTransformerEmbedder


def open_store(
    dsn: str,
    *,
    schema_name: str = "binnacle",
    embedder: binnacle_core.Embedder | None = None,
) -> binnacle_core.Binnacle:
    """Build a Binnacle client for `dsn`. Does no I/O: nothing connects until a store call.

    Args:
        dsn: the PostgreSQL connection string.
        schema_name: the Binnacle schema; tests pass a scratch schema.
        embedder: the embedder to configure; `None` makes the bge-m3 adapter
            (`SentenceTransformerEmbedder`), which loads no model until its first `embed`.

    Returns:
        A client the caller must close with `aclose()`.

    Raises:
        EmbedderError: `embedder` is None and the `embeddings` extra is not installed (E2);
            the message names the install command.
        binnacle_core.ConfigError: `schema_name` is not a valid identifier.
    """
    config = binnacle_core.BinnacleConfig(
        dsn=dsn,
        schema_name=schema_name,
        embedder=SentenceTransformerEmbedder() if embedder is None else embedder,
        embedding_dim=EMBEDDING_DIM,
    )
    return binnacle_core.Binnacle(config)
