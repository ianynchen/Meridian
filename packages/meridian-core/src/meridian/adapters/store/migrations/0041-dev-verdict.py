"""The PR verdict of a run: the verdict, the head it is for, its reasons, the id of the PR comment
that shows it, and who merged the PR and when. No state changes, so the rollback refuses nothing."""

from yoyo import step

__depends__ = {"0040-dev-review"}

steps = [
    step(
        """
        ALTER TABLE dev_run
            ADD COLUMN verdict            text CHECK (verdict IN ('checking', 'passes', 'has_issues')),
            ADD COLUMN verdict_sha        text,
            ADD COLUMN verdict_reasons    jsonb NOT NULL DEFAULT '[]',
            ADD COLUMN verdict_comment_id bigint,
            ADD COLUMN merged_by          text,
            ADD COLUMN merged_at          timestamptz
        """,
        """
        ALTER TABLE dev_run
            DROP COLUMN verdict, DROP COLUMN verdict_sha, DROP COLUMN verdict_reasons,
            DROP COLUMN verdict_comment_id, DROP COLUMN merged_by, DROP COLUMN merged_at
        """,
    ),
]
