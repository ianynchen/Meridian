"""The command's Binnacle client: the one place the CLI configures the store.

The store's vectors have the pinned model's width (`EMBEDDING_DIM`); a schema made with
another width is refused by `migrate()` (`EmbeddingDimensionMismatch`), never repaired.
"""

import binnacle_core

from meridian.adapters.integrations.embedding import EMBEDDING_DIM, SentenceTransformerEmbedder


def open_store(
    dsn: str | None = None,
    *,
    pool: object | None = None,
    schema_name: str = "binnacle",
    embedder: binnacle_core.Embedder | None = None,
) -> binnacle_core.Binnacle:
    """Build a Binnacle client for `dsn` or `pool` (exactly one). Does no I/O: nothing
    connects until a store call.

    Args:
        dsn: the PostgreSQL connection string.
        pool: an open `AsyncConnectionPool` with the `dict_row` row factory; the caller keeps
            ownership (`aclose()` leaves it open). `migrate()` needs a `dsn` client.
        schema_name: the Binnacle schema; tests pass a scratch schema.
        embedder: the embedder to configure; `None` makes the bge-m3 adapter
            (`SentenceTransformerEmbedder`), which loads no model until its first `embed`.

    Returns:
        A client the caller must close with `aclose()`.

    Raises:
        EmbedderError: `embedder` is None and the `embeddings` extra is not installed (E2);
            the message names the install command.
        binnacle_core.ConfigError: `schema_name` is not a valid identifier, or not exactly
            one of `dsn` and `pool` is given.
    """
    config = binnacle_core.BinnacleConfig(
        dsn=dsn,
        pool=pool,
        schema_name=schema_name,
        embedder=SentenceTransformerEmbedder() if embedder is None else embedder,
        embedding_dim=EMBEDDING_DIM,
    )
    return binnacle_core.Binnacle(config)
