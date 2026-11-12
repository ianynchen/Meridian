"""Decision ingestion: map decision records to Binnacle decisions (spec decision-ingestion).

This package is pure except `run.py`, the one module that drives the store. The rest reads
already-loaded records and builds `binnacle_core` values; the filesystem and the embedder
stay behind ports.
"""

from typing import Final
from uuid import UUID, uuid5

from meridian.domain.decisions import Status

# Fixed forever: changing it changes every decision id and orphans the stored records.
NAMESPACE: Final = UUID("1801c4ed-265d-446c-8941-985904fa2d5f")
DEFAULT_DOMAIN: Final = "architecture"
# Only these statuses are written (D1); the others are reported, never ingested.
INGESTED_STATUSES: Final = frozenset({Status.ACCEPTED, Status.SUPERSEDED})


def decision_uuid(global_id: str) -> UUID:
    """The store id of a record: a UUIDv5 of its global id (`meridian:DEC-0001`) in `NAMESPACE`.

    Deterministic, so a re-run addresses the same stored decision.
    """
    return uuid5(NAMESPACE, global_id)
