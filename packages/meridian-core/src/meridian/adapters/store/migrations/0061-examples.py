"""The parts of a surprising example (MERIDIAN-295): the column `thread.example`. Null for an
item that is no example."""

from yoyo import step

__depends__ = {"0060-start-check"}

steps = [
    step(
        "ALTER TABLE thread ADD COLUMN example jsonb",
        "ALTER TABLE thread DROP COLUMN example",
    ),
]
