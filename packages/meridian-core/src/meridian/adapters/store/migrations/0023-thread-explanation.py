"""The explanation of a review item (readable-items §3.5): the explain session's four parts,
on the item's thread. Not a thread message: answer runs read the messages, and an agent's
explanation must never read as the owner's answer. Null for an item with no explanation."""

from yoyo import step

__depends__ = {"0022-consistency-verb"}

steps = [
    step(
        "ALTER TABLE thread ADD COLUMN explanation jsonb",
        "ALTER TABLE thread DROP COLUMN explanation",
    ),
]
