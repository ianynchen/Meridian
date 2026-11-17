"""Out of date: the exact test of whether a suggestion still fits (DEC-0020 rule 7).

A suggestion records the hash of every block its changes read. It is out of date when one
of those blocks changed or is gone in the latest revision. Pure functions; nothing here
does I/O.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence

from meridian.domain.authoring.model import StoredContent


def _block_hashes(content: StoredContent) -> dict[str, str]:
    """block id -> sha256 of its content: a narrative block's normalized text, an item's
    fields without `authored_by` (who wrote it is not content)."""
    found: dict[str, object] = {}
    for blocks in content.narrative.values():
        found |= {str(b.block_id): b.text for b in blocks}
    for items in content.structured.values():
        found |= {
            str(i["block_id"]): {k: v for k, v in i.items() if k != "authored_by"} for i in items
        }
    return {
        block_id: hashlib.sha256(
            json.dumps(value, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        for block_id, value in found.items()
    }


def read_hashes(base: StoredContent, changes: Sequence[Mapping[str, object]]) -> dict[str, str]:
    """{block id: hash} of every block `changes` read in `base`: each `block_id` a change
    targets and each `after` an insert is anchored to. An id `base` does not hold is left
    out (accept refuses it as an unknown block)."""
    hashes = _block_hashes(base)
    read = {change.get(key) for change in changes for key in ("block_id", "after")}
    return {b: hashes[b] for b in read if isinstance(b, str) and b in hashes}


def is_out_of_date(read: Mapping[str, str], latest: StoredContent) -> bool:
    """True when a block in `read` changed or is gone in `latest`."""
    hashes = _block_hashes(latest)
    return any(hashes.get(block_id) != digest for block_id, digest in read.items())
