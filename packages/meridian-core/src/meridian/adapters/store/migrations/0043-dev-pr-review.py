"""The review of the PR: the run state `pr_review` and the column `pr_review_sha` (the head that
the last review read). The rollback is refused while a run is in `pr_review`."""

from yoyo import step

__depends__ = {"0042-dev-pr-rounds"}

_OLD = (
    "'waiting', 'coding', 'coded', 'stopped', 'failed', 'interrupted', 'merged', 'closed',"
    " 'review', 'fixing', 'gate', 'pr_open'"
)
_NEW = f"{_OLD}, 'pr_review'"

steps = [
    step(
        f"""
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_NEW}));
        ALTER TABLE dev_run ADD COLUMN pr_review_sha text
        """,
        f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM dev_run WHERE state = 'pr_review') THEN
                RAISE EXCEPTION 'a run is in pr_review: close or stop it first';
            END IF;
        END $$;
        ALTER TABLE dev_run DROP COLUMN pr_review_sha;
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_OLD}))
        """,
    ),
]
