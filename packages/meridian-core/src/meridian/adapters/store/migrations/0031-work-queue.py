"""The work queue (MERIDIAN-118): one queue per TDD, the work orders of its ratified plans in one
order.

`work_queue` holds the build (when, by whom, the revisions it read); `work_queue_entry` one row per
work order. `position` is the entry's place in the queue's order; `wave` is NULL for a waiting entry.
`plan_id` and `plan_revision_id` are plain ids: a queue may outlive the revision it read.
"""

from yoyo import step

__depends__ = {"0030-research-skip-verb"}

steps = [
    step(
        """
        CREATE TABLE work_queue (
            tdd_id   uuid PRIMARY KEY REFERENCES document(id) ON DELETE CASCADE,
            built_at timestamptz NOT NULL DEFAULT now(),
            built_by text NOT NULL,
            sources  jsonb NOT NULL
        );
        CREATE TABLE work_queue_entry (
            tdd_id           uuid NOT NULL REFERENCES work_queue(tdd_id) ON DELETE CASCADE,
            plan_id          uuid NOT NULL,
            plan_revision_id uuid NOT NULL,
            component        text NOT NULL,
            work_order       text NOT NULL,
            title            text NOT NULL,
            wave             int,
            rank             int NOT NULL,
            position         int NOT NULL,
            moved            boolean NOT NULL,
            waiting          jsonb,
            needs            jsonb NOT NULL,
            modules          jsonb NOT NULL,
            PRIMARY KEY (tdd_id, plan_id, work_order)
        )
        """,
        "DROP TABLE work_queue_entry; DROP TABLE work_queue",
    ),
]
