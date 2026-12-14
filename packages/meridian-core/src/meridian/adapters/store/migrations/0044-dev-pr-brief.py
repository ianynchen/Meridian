"""The review brief of the PR: the run state `pr_brief`, the column `brief` (the brief) and the
column `brief_sha` (the head that the brief read). The rollback is refused while a run is in
`pr_brief`."""

from yoyo import step

__depends__ = {"0043-dev-pr-review"}

_OLD = (
    "'waiting', 'coding', 'coded', 'stopped', 'failed', 'interrupted', 'merged', 'closed',"
    " 'review', 'fixing', 'gate', 'pr_open', 'pr_review'"
)
_NEW = f"{_OLD}, 'pr_brief'"

steps = [
    step(
        f"""
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_NEW}));
        ALTER TABLE dev_run ADD COLUMN brief jsonb, ADD COLUMN brief_sha text
        """,
        f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM dev_run WHERE state = 'pr_brief') THEN
                RAISE EXCEPTION 'a run is in pr_brief: close or stop it first';
            END IF;
        END $$;
        ALTER TABLE dev_run DROP COLUMN brief, DROP COLUMN brief_sha;
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_OLD}))
        """,
    ),
]
