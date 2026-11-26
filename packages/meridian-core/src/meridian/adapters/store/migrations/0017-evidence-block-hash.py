"""The hash of the block that holds an evidence marker, on each `evidence_check` row
(design-evidence §1.4). A review skips a verified cite only while the text of its block is
the same: a statement rewritten around a kept cite is read again. Old rows have none, so
their cites are read once more."""

from yoyo import step

__depends__ = {"0016-evidence-check"}

steps = [
    step(
        "ALTER TABLE evidence_check ADD COLUMN block_hash text",
        "ALTER TABLE evidence_check DROP COLUMN block_hash",
    ),
]
