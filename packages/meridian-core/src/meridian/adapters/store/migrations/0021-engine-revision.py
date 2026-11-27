"""A revision that Meridian saves (design-review-loop §6): code attaches the cites that a review
found true in one revision by `engine:meridian`, with a `note` for the revision history. The
rollback's CHECK is `NOT VALID`, as 0006, so a database that holds such a revision can still
roll back."""

from yoyo import step

__depends__ = {"0020-builder-verb"}

steps = [
    step(
        "ALTER TABLE revision DROP CONSTRAINT revision_saved_by_check"
        "; ALTER TABLE revision ADD CONSTRAINT revision_saved_by_check"
        " CHECK (saved_by LIKE 'human:_%' OR saved_by = 'engine:meridian')"
        "; ALTER TABLE revision ADD COLUMN note text",
        "ALTER TABLE revision DROP COLUMN note"
        "; ALTER TABLE revision DROP CONSTRAINT revision_saved_by_check"
        "; ALTER TABLE revision ADD CONSTRAINT revision_saved_by_check"
        " CHECK (saved_by LIKE 'human:_%') NOT VALID",
    ),
]
