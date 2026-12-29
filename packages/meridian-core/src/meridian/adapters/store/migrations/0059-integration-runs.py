"""An integration run (MERIDIAN-158): `dev_run.integration` has the files that only the test agent
may change, and the session of the correction agent. NULL for a component run."""

from yoyo import step

__depends__ = {"0058-projects"}

steps = [
    step(
        "ALTER TABLE dev_run ADD COLUMN integration jsonb",
        "ALTER TABLE dev_run DROP COLUMN integration",
    ),
]
