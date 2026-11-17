"""The balance between human and agent on items (DEC-0019; journey §4), and the agent's
suggestions (DEC-0020).

`thread` gains `reopened_at` (a review reopens an item once), `reopened_reason` (the
operator's reason the review challenged, kept after an overrule) and the `overruled` state;
`review_request.reason` gains `deferral` (tied to its thread, like `rejection`) and
`requested` (the operator's Review). `thread_message.created_at` takes
`clock_timestamp()`, so messages written in one transaction keep their order. 0001's CHECKs are unnamed, so, as in 0002, they are
found in `pg_constraint` by what they check and replaced by named ones. `suggestion` holds
each suggestion of a run beside the document, with the hash of every block it reads; "out of
date" is derived from those hashes, not stored.
"""

from yoyo import step

__depends__ = {"0003-agent-run"}


def _drop_check(table: str, pattern: str) -> str:
    return f"""
    DO $$
    DECLARE c record;
    BEGIN
        FOR c IN
            SELECT conname FROM pg_constraint
            WHERE conrelid = '{table}'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '{pattern}'
        LOOP
            EXECUTE format('ALTER TABLE {table} DROP CONSTRAINT %I', c.conname);
        END LOOP;
    END $$
"""


_THREAD_STATES = (
    "'open','accepted','rejected','edited','answered','addressed','withdrawn','deferred'"
)

steps = [
    step(
        "ALTER TABLE thread ADD COLUMN reopened_at timestamptz,"
        " ADD COLUMN reopened_reason text; "
        + _drop_check("thread", "%state = ANY%")
        + "; ALTER TABLE thread ADD CONSTRAINT thread_state_check"
        + f" CHECK (state IN ({_THREAD_STATES},'overruled'))",
        "ALTER TABLE thread DROP CONSTRAINT thread_state_check"
        + f"; ALTER TABLE thread ADD CHECK (state IN ({_THREAD_STATES}))"
        + "; ALTER TABLE thread DROP COLUMN reopened_at, DROP COLUMN reopened_reason",
    ),
    step(
        _drop_check("review_request", "%reason = ANY%")
        + ";"
        + _drop_check("review_request", "%thread_id IS NOT NULL%")
        + "; ALTER TABLE review_request ADD CONSTRAINT review_request_reason_check"
        + " CHECK (reason IN ('save','rejection','deferral','requested'))"
        + "; ALTER TABLE review_request ADD CONSTRAINT review_request_thread_check"
        + " CHECK ((reason IN ('rejection','deferral')) = (thread_id IS NOT NULL))",
        "ALTER TABLE review_request DROP CONSTRAINT review_request_reason_check,"
        + " DROP CONSTRAINT review_request_thread_check"
        + "; ALTER TABLE review_request ADD CHECK (reason IN ('save','rejection')),"
        + " ADD CHECK ((reason = 'rejection') = (thread_id IS NOT NULL))",
    ),
    step(
        "ALTER TABLE thread_message ALTER COLUMN created_at SET DEFAULT clock_timestamp()",
        "ALTER TABLE thread_message ALTER COLUMN created_at SET DEFAULT now()",
    ),
    step(
        """
        CREATE TABLE suggestion (
          id uuid PRIMARY KEY,
          document_id uuid NOT NULL REFERENCES document(id),
          run_id uuid NOT NULL REFERENCES agent_run(id),
          base_revision_id uuid NOT NULL REFERENCES revision(id),
          ordinal int NOT NULL,
          reason text NOT NULL,                -- the agent's one-line why, citing the note
          changes jsonb NOT NULL,              -- the agent's changes as written (labels, not ids), applied together
          read_hashes jsonb NOT NULL,          -- {block_id: normalized-text hash} of every block the changes read
          state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','accepted','rejected')),
          state_reason text,
          accepted_revision_id uuid REFERENCES revision(id),
          created_at timestamptz NOT NULL DEFAULT now(),
          decided_at timestamptz,
          CHECK (state <> 'rejected' OR state_reason IS NOT NULL),
          CHECK ((state = 'accepted') = (accepted_revision_id IS NOT NULL))
        );
        CREATE INDEX suggestion_waiting_idx ON suggestion (document_id) WHERE state = 'waiting'
        """,
        "DROP TABLE suggestion",
    ),
]
