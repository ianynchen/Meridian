"""The development runs (the development stage): one `dev_run` per work order that a coding
agent works on, its audit trail `dev_event`, and `dev_queue`, one row per TDD whose development
is started. `plan_id` and `plan_revision_id` are plain ids, as in the work queue; `repo_id` has
no foreign key, so a removed repo keeps its runs. A run that is not `merged` or `closed` is
unique per work order."""

from yoyo import step

__depends__ = {"0038-work-order-tier"}

steps = [
    step(
        """
        CREATE TABLE dev_queue (
            tdd_id            uuid PRIMARY KEY REFERENCES document(id) ON DELETE CASCADE,
            started_from_wave int NOT NULL,
            paused            boolean NOT NULL DEFAULT false
        );
        CREATE TABLE dev_run (
            id               uuid PRIMARY KEY,
            tdd_id           uuid NOT NULL REFERENCES dev_queue(tdd_id) ON DELETE CASCADE,
            plan_id          uuid NOT NULL,
            plan_revision_id uuid NOT NULL,
            component        text NOT NULL,
            work_order       text NOT NULL,
            title            text NOT NULL,
            repo_id          uuid NOT NULL,
            branch           text NOT NULL,
            base_ref         text NOT NULL,
            base_sha         text,
            head_sha         text,
            state            text NOT NULL CHECK (state IN ('waiting', 'coding', 'coded',
                'stopped', 'failed', 'interrupted', 'merged', 'closed')),
            tier_start       text NOT NULL,
            tier_now         text NOT NULL,
            session_id       text,
            report           jsonb,
            gap_document_id  uuid,
            gap_thread_id    uuid,
            stop_reason      text,
            error            text,
            created_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at       timestamptz,
            ended_at         timestamptz
        );
        CREATE UNIQUE INDEX dev_run_active ON dev_run (tdd_id, plan_id, work_order)
            WHERE state NOT IN ('merged', 'closed');
        CREATE INDEX dev_run_state ON dev_run (state, created_at, id);
        CREATE TABLE dev_event (
            id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id uuid NOT NULL REFERENCES dev_run(id) ON DELETE CASCADE,
            at     timestamptz NOT NULL DEFAULT clock_timestamp(),
            actor  text NOT NULL,
            kind   text NOT NULL,
            sha    text,
            detail jsonb NOT NULL DEFAULT '{}'
        );
        CREATE INDEX dev_event_run ON dev_event (run_id, id)
        """,
        "DROP TABLE dev_event; DROP TABLE dev_run; DROP TABLE dev_queue",
    ),
]
