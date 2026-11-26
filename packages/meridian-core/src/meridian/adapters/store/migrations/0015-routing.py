"""Routing: a child's finding on its parent goes to the parent (design-evidence §2).

`thread.origin_document_id` names the child document that raised the item on this (parent)
document; NULL for every other item. The child's Ratify waits while such an item is open.
The rollback drops the column: a routed item then reads as an item of the parent.
"""

from yoyo import step

__depends__ = {"0014-two-ratings"}

steps = [
    step(
        "ALTER TABLE thread ADD COLUMN origin_document_id uuid REFERENCES document(id)",
        "ALTER TABLE thread DROP COLUMN origin_document_id",
    ),
]
