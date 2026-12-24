"""The session history (MERIDIAN-242): the table `agent_session`, one row for each opening of an
agent session. `run_id` has no foreign key: it names a row of `agent_run` or of `dev_run`
(`run_kind` says which), and a row can have no run. `session_id` is not unique: a coding session
opens again for a fix round."""

from yoyo import step

__depends__ = {"0053-decision-check"}

steps = [
    step(
        """
        CREATE TABLE agent_session (
            id          uuid PRIMARY KEY,
            session_id  text NOT NULL,
            run_kind    text CHECK (run_kind IN ('document', 'development')),
            run_id      uuid,
            verb        text,
            step        text,
            backend     text NOT NULL,
            model       text NOT NULL,
            effort      text,
            prompts     jsonb NOT NULL,
            turns       int NOT NULL CHECK (turns >= 0),
            outcome     text NOT NULL CHECK (outcome IN ('answered', 'failed', 'stopped')),
            reason      text,
            usage       jsonb NOT NULL,
            cost_usd    double precision,
            started_at  timestamptz NOT NULL,
            ended_at    timestamptz NOT NULL,
            trace_id    text,
            CHECK ((run_kind IS NULL) = (run_id IS NULL))
        );
        CREATE INDEX agent_session_run ON agent_session (run_id)
        """,
        "DROP TABLE agent_session",
    ),
]
