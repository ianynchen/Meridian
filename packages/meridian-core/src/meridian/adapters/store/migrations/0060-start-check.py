"""The start check (MERIDIAN-293): the start command of a repo, and `start_check`, one row for
each start of the app on `main`. `repo_id` has no foreign key, as `dev_run` has none. A
`waiting` or `running` check is unique for a TDD and repo."""

from yoyo import step

__depends__ = {"0059-integration-runs"}

steps = [
    step(
        """
        ALTER TABLE repo
            ADD COLUMN start_command      text,
            ADD COLUMN start_confirmed_at timestamptz
        """,
        """
        ALTER TABLE repo
            DROP COLUMN start_command,
            DROP COLUMN start_confirmed_at
        """,
    ),
    step(
        """
        CREATE TABLE start_check (
            id         uuid PRIMARY KEY,
            tdd_id     uuid NOT NULL REFERENCES dev_queue(tdd_id) ON DELETE CASCADE,
            repo_id    uuid NOT NULL,
            state      text NOT NULL CHECK (state IN ('waiting', 'running', 'passed', 'red',
                'skipped', 'interrupted')),
            sha        text,
            reason     text,
            output     text NOT NULL DEFAULT '',
            actor      text NOT NULL,
            skipped_by text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at timestamptz,
            ended_at   timestamptz
        );
        CREATE UNIQUE INDEX start_check_active ON start_check (tdd_id, repo_id)
            WHERE state IN ('waiting', 'running');
        CREATE INDEX start_check_state ON start_check (state, created_at, id)
        """,
        "DROP TABLE start_check",
    ),
]
