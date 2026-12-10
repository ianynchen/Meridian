"""The check command of a repo (MERIDIAN-151): the one command that runs its checks. The agent's
proposal (`check_proposed`, JSON: `command`, `has_ci`, `why`, `unsure`, `files_hash`, or `error`
and `files_hash`) never changes the command the owner confirmed (`check_command`,
`has_ci`, `check_confirmed_at`)."""

from yoyo import step

__depends__ = {"0036-ticket-link"}

steps = [
    step(
        """
        ALTER TABLE system_repo
            ADD COLUMN check_command      text,
            ADD COLUMN check_proposed     jsonb,
            ADD COLUMN has_ci             boolean,
            ADD COLUMN check_confirmed_at timestamptz
        """,
        """
        ALTER TABLE system_repo
            DROP COLUMN check_command,
            DROP COLUMN check_proposed,
            DROP COLUMN has_ci,
            DROP COLUMN check_confirmed_at
        """,
    ),
]
