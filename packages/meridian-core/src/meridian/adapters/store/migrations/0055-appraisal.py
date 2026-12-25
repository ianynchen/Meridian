"""The appraisal of the agents' items (MERIDIAN-256). `thread.session_id` is the agent session that
wrote the item (NULL: code or a person wrote it, or the item is older than this migration). It
has no foreign key: `agent_session.session_id` is not unique, and that row comes after the item.
`agent_session.declaration` is the declaration version that the session used.

`appraisal` has the results of the appraiser: one row for each item and view, and the rows of a
round as a whole. Its two unique indexes keep a second appraisal of the same items out."""

from yoyo import step

__depends__ = {"0054-agent-session"}

steps = [
    step(
        "ALTER TABLE thread ADD COLUMN session_id text",
        "ALTER TABLE thread DROP COLUMN session_id",
    ),
    step(
        "ALTER TABLE agent_session ADD COLUMN declaration int",
        "ALTER TABLE agent_session DROP COLUMN declaration",
    ),
    step(
        """
        CREATE TABLE appraisal (
            id           uuid PRIMARY KEY,
            document_id  uuid NOT NULL REFERENCES document(id),
            view         text NOT NULL
                         CHECK (view IN ('raised','missed','round','not-asked','later-text')),
            run_id       uuid REFERENCES agent_run(id),
            thread_id    uuid REFERENCES thread(id),
            session_id   text NOT NULL,
            topic        text NOT NULL,
            reason       text NOT NULL,
            quote        text NOT NULL,
            need         text,
            document     text,
            form         text,
            missed       text,
            threads      uuid[] NOT NULL,
            sure         boolean NOT NULL,
            created_at   timestamptz NOT NULL,
            corrected    jsonb,
            corrected_by text,
            corrected_at timestamptz,
            CHECK ((view IN ('raised','missed')) = (thread_id IS NOT NULL)),
            CHECK (view <> 'round' OR run_id IS NOT NULL)
        );
        CREATE UNIQUE INDEX appraisal_item ON appraisal (thread_id, view);
        CREATE UNIQUE INDEX appraisal_round ON appraisal (run_id) WHERE view = 'round';
        CREATE INDEX appraisal_document ON appraisal (document_id, created_at)
        """,
        "DROP TABLE appraisal",
    ),
]
