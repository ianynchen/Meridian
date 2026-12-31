"""The owner's decision on a problem outside the task (MERIDIAN-296): `outside_problem`, one row for
each problem that got a press. `repo_id` has no foreign key, as `dev_run` has none: a decision stays
when the repo leaves Systems."""

from yoyo import step

__depends__ = {"0061-examples"}

steps = [
    step(
        """
        CREATE TABLE outside_problem (
            key         text PRIMARY KEY,
            repo_id     uuid NOT NULL,
            path        text,
            quote       text NOT NULL,
            run_id      uuid NOT NULL REFERENCES dev_run(id),
            finding_id  uuid NOT NULL REFERENCES dev_finding(id),
            state       text NOT NULL CHECK (state IN ('pending', 'failed', 'ticket', 'dropped')),
            target      text,
            external_id text,
            number      text,
            url         text,
            error       text,
            actor       text NOT NULL,
            decided_at  timestamptz NOT NULL DEFAULT clock_timestamp()
        )
        """,
        "DROP TABLE outside_problem",
    ),
]
