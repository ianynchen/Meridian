"""Ticket links (MERIDIAN-145): the map from a work order to the ticket made for it, one row for
each work order and tracker target. The row is written `pending` before a create and set `made`
after. `ticket_run` is the one-run-per-TDD guard; `serve` clears it at start."""

from yoyo import step

__depends__ = {"0035-repo-names"}

steps = [
    step(
        """
        CREATE TABLE ticket_link (
            tdd_id           uuid NOT NULL REFERENCES document(id) ON DELETE CASCADE,
            plan_id          uuid NOT NULL,
            work_order       text NOT NULL,
            target           text NOT NULL,
            dedupe_key       text PRIMARY KEY,
            tracker_host     text NOT NULL,
            external_id      text,
            number           text,
            url              text,
            state            text NOT NULL DEFAULT 'pending'
                             CHECK (state IN ('pending', 'made', 'failed', 'moved')),
            error            text,
            plan_revision_id uuid,
            made_at          timestamptz,
            removed_noted_at timestamptz,
            blocked_by_done  jsonb NOT NULL DEFAULT '[]',
            left_open        boolean NOT NULL DEFAULT false
        );
        CREATE INDEX ticket_link_tdd_id ON ticket_link (tdd_id);
        CREATE TABLE ticket_run (
            tdd_id     uuid PRIMARY KEY REFERENCES document(id) ON DELETE CASCADE,
            started_at timestamptz NOT NULL DEFAULT now()
        )
        """,
        "DROP TABLE ticket_run; DROP TABLE ticket_link",
    ),
]
