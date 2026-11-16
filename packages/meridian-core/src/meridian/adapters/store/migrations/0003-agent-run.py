"""Agent runs and the per-document run lock (journey §2, "Run records and the lock").

One row per agent run. The partial unique index `agent_run_lock` allows one `running` run
per document: that index is the lock, and the store refuses other writes on the document
while it holds.
"""

from yoyo import step

__depends__ = {"0002-tdd-rename"}

steps = [
    step(
        """
        CREATE TABLE agent_run (
            id               uuid PRIMARY KEY,
            document_id      uuid NOT NULL REFERENCES document(id),
            verb             text NOT NULL CHECK (verb IN ('draft','revise','review','extract','detail')),
            base_revision_id uuid REFERENCES revision(id),
            state            text NOT NULL CHECK (state IN ('running','succeeded','failed')),
            reason           text,
            attempts         int  NOT NULL DEFAULT 0,
            usage            jsonb,
            started_at       timestamptz NOT NULL DEFAULT now(),
            ended_at         timestamptz,
            CHECK ((state = 'failed') = (reason IS NOT NULL)),
            CHECK ((state = 'running') = (ended_at IS NULL))
        );
        CREATE UNIQUE INDEX agent_run_lock ON agent_run (document_id) WHERE state = 'running'
        """,
        "DROP TABLE agent_run",
    ),
]
