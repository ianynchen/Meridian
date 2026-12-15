"""The asked round: the owner asks for one more fix round of a PR, also past the cap. The taker
clears the mark as it takes the run. No state changes, so the rollback refuses nothing."""

from yoyo import step

__depends__ = {"0044-dev-pr-brief"}

steps = [
    step(
        "ALTER TABLE dev_run ADD COLUMN asked boolean NOT NULL DEFAULT false",
        "ALTER TABLE dev_run DROP COLUMN asked",
    ),
]
