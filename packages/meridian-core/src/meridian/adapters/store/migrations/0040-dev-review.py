"""The review before the PR: four new run states (`review`, `fixing`, `gate`, `pr_open`), the
columns that the review loop and the PR need, and `dev_finding`, one row per finding that a
reviewer or a check raises on a run. The rollback is refused while a run is in a new state."""

from yoyo import step

__depends__ = {"0039-development"}

_OLD = "'waiting', 'coding', 'coded', 'stopped', 'failed', 'interrupted', 'merged', 'closed'"
_NEW = f"{_OLD}, 'review', 'fixing', 'gate', 'pr_open'"

steps = [
    step(
        f"""
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_NEW}));
        ALTER TABLE dev_run
            ADD COLUMN rounds_pre   int NOT NULL DEFAULT 0,
            ADD COLUMN reviewed_sha text,
            ADD COLUMN pr_number    int,
            ADD COLUMN pr_url       text;
        CREATE TABLE dev_finding (
            id         uuid PRIMARY KEY,
            run_id     uuid NOT NULL REFERENCES dev_run(id) ON DELETE CASCADE,
            stage      text NOT NULL CHECK (stage IN ('pre_pr', 'pr')),
            round      int NOT NULL,
            source     text NOT NULL,
            severity   text NOT NULL CHECK (severity IN ('important', 'nit', 'pre_existing')),
            path       text,
            line       int,
            quote      text,
            scenario   text NOT NULL,
            why        text NOT NULL DEFAULT '',
            detail     jsonb NOT NULL DEFAULT '{{}}',
            state      text NOT NULL CHECK (state IN ('open', 'fixed', 'disputed',
                'dispute_accepted', 'dispute_rejected', 'overruled', 'dropped')),
            raised_sha text,
            closed_sha text,
            dispute    text,
            answer     text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX dev_finding_run ON dev_finding (run_id, created_at, id)
        """,
        f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM dev_run
                WHERE state IN ('review', 'fixing', 'gate', 'pr_open')) THEN
                RAISE EXCEPTION 'a run is in a review state: close or stop it first';
            END IF;
        END $$;
        DROP TABLE dev_finding;
        ALTER TABLE dev_run
            DROP COLUMN rounds_pre, DROP COLUMN reviewed_sha,
            DROP COLUMN pr_number, DROP COLUMN pr_url;
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_OLD}))
        """,
    ),
]
