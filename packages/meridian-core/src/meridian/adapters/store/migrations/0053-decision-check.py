"""The check of a change against the decisions (MERIDIAN-223): the run state `pr_decisions`, the
finding state `deferred`, the columns `dev_run.decisions_sha` (the head of the last full check) and
`dev_run.check_asked`, and the table `decision_deferral`: its `repo_id` has no
foreign key, as that of `dev_run`, so a repo with a deferral can be removed. The rollback is refused
while a run is in `pr_decisions` or a finding is `deferred`."""

from yoyo import step

__depends__ = {"0052-pin-proposals"}

_OLD_RUN = (
    "'waiting', 'coding', 'coded', 'stopped', 'failed', 'interrupted', 'merged', 'closed',"
    " 'review', 'fixing', 'gate', 'pr_open', 'pr_review', 'pr_brief'"
)
_NEW_RUN = f"{_OLD_RUN}, 'pr_decisions'"
_OLD_FINDING = (
    "'open', 'fixed', 'disputed', 'dispute_accepted', 'dispute_rejected', 'overruled', 'dropped'"
)
_NEW_FINDING = f"{_OLD_FINDING}, 'deferred'"

steps = [
    step(
        f"""
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_NEW_RUN}));
        ALTER TABLE dev_run ADD COLUMN decisions_sha text,
            ADD COLUMN check_asked boolean NOT NULL DEFAULT false;
        ALTER TABLE dev_finding DROP CONSTRAINT dev_finding_state_check;
        ALTER TABLE dev_finding ADD CONSTRAINT dev_finding_state_check
            CHECK (state IN ({_NEW_FINDING}));
        CREATE TABLE decision_deferral (
            id          uuid PRIMARY KEY,
            decision_id uuid NOT NULL,
            repo_id     uuid NOT NULL,
            module_id   uuid REFERENCES module(id) ON DELETE SET NULL,
            path        text NOT NULL,
            line        int NOT NULL,
            quote       text NOT NULL,
            difference  text NOT NULL,
            reason      text NOT NULL,
            run_id      uuid NOT NULL REFERENCES dev_run(id),
            finding_id  uuid NOT NULL REFERENCES dev_finding(id),
            tdd_id      uuid NOT NULL,
            work_order  text NOT NULL,
            deferred_by text NOT NULL,
            deferred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            closed_at   timestamptz
        );
        CREATE INDEX decision_deferral_repo ON decision_deferral (repo_id) WHERE closed_at IS NULL;
        CREATE INDEX decision_deferral_decision ON decision_deferral (decision_id)
            WHERE closed_at IS NULL
        """,
        f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM dev_run WHERE state = 'pr_decisions') THEN
                RAISE EXCEPTION 'a run is in pr_decisions: close or stop it first';
            END IF;
            IF EXISTS (SELECT 1 FROM dev_finding WHERE state = 'deferred') THEN
                RAISE EXCEPTION 'a finding is deferred: close its run first';
            END IF;
        END $$;
        DROP TABLE decision_deferral;
        ALTER TABLE dev_finding DROP CONSTRAINT dev_finding_state_check;
        ALTER TABLE dev_finding ADD CONSTRAINT dev_finding_state_check
            CHECK (state IN ({_OLD_FINDING}));
        ALTER TABLE dev_run DROP COLUMN decisions_sha, DROP COLUMN check_asked;
        ALTER TABLE dev_run DROP CONSTRAINT dev_run_state_check;
        ALTER TABLE dev_run ADD CONSTRAINT dev_run_state_check CHECK (state IN ({_OLD_RUN}))
        """,
    ),
]
