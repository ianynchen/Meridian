"""The improvements of a prompt (MERIDIAN-259): one row for each start. `report` is what it tried and
found, as `application/improvement/report.py` writes it. `outcome` is that of the final verdict.
The unique index permits one running row."""

from yoyo import step

__depends__ = {"0055-appraisal"}

steps = [
    step(
        """
        CREATE TABLE improvements (
            id          uuid PRIMARY KEY,
            prompt      text NOT NULL,
            state       text NOT NULL CHECK (state IN ('running','ended','failed','stopped')),
            rounds      int NOT NULL,
            started_by  text NOT NULL,
            started_at  timestamptz NOT NULL,
            ended_at    timestamptz,
            start_texts jsonb NOT NULL,
            best_texts  jsonb,
            report      jsonb NOT NULL,
            outcome     text,
            error       text,
            CHECK ((state = 'running') = (ended_at IS NULL)),
            CHECK ((state = 'ended') = (outcome IS NOT NULL))
        );
        CREATE UNIQUE INDEX improvements_running ON improvements (state) WHERE state = 'running'
        """,
        "DROP TABLE improvements",
    )
]
