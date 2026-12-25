"""The appraisal of the agents' items (MERIDIAN-256). `thread.session_id` is the agent session that
wrote the item (NULL: code or a person wrote it, or the item is older than this migration). It
has no foreign key: `agent_session.session_id` is not unique, and that row comes after the item.
`agent_session.declaration` is the declaration version that the session used."""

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
]
