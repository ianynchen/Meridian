"""The loop after the PR: the rounds spent after the PR (apart from `rounds_pre`) and the tier of
the run when the PR opened. No state changes, so the rollback refuses nothing."""

from yoyo import step

__depends__ = {"0041-dev-verdict"}

steps = [
    step(
        """
        ALTER TABLE dev_run
            ADD COLUMN rounds_post int NOT NULL DEFAULT 0,
            ADD COLUMN tier_pr     text CHECK (tier_pr IN ('small', 'standard', 'complex'))
        """,
        "ALTER TABLE dev_run DROP COLUMN rounds_post, DROP COLUMN tier_pr",
    ),
]
