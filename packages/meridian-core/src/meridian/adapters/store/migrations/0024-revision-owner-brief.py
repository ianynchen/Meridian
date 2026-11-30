"""The owner brief of a reviewed revision (owner-brief §3.5): the five parts of one model
session, each statement with its cited blocks resolved. Not part of the document: no review
reads it and nobody ratifies it. Null for a revision with no owner brief."""

from yoyo import step

__depends__ = {"0023-thread-explanation"}

steps = [
    step(
        "ALTER TABLE revision ADD COLUMN owner_brief jsonb",
        "ALTER TABLE revision DROP COLUMN owner_brief",
    ),
]
