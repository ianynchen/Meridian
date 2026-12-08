"""Repo names (MERIDIAN-144): each repo of a system gets a short stable name that a TDD uses to
name the repo of a component. Rows made before this fill it from the last part of the URL
without `.git`; a clash in one system gets `-2`, `-3` by position."""

from yoyo import step

__depends__ = {"0034-systems"}

steps = [
    step(
        """
        ALTER TABLE system_repo ADD COLUMN name text;
        WITH base AS (
            SELECT id, system_id, position,
                   coalesce(nullif(trim(both '-' from regexp_replace(lower(regexp_replace(
                       regexp_replace(url, '/+$', ''), '^.*[/:]', '')), '(\\.git)?$|[^a-z0-9-]+',
                       '-', 'g')), ''), 'repo') AS stem
            FROM system_repo
        ), numbered AS (
            SELECT id, stem,
                   row_number() OVER (PARTITION BY system_id, stem ORDER BY position) AS n
            FROM base
        )
        UPDATE system_repo r
           SET name = CASE WHEN n = 1 THEN stem ELSE stem || '-' || n END
          FROM numbered WHERE numbered.id = r.id;
        ALTER TABLE system_repo
            ALTER COLUMN name SET NOT NULL,
            ADD CONSTRAINT system_repo_name_shape CHECK (name ~ '^[a-z0-9][a-z0-9-]*$'),
            ADD CONSTRAINT system_repo_system_id_name_key UNIQUE (system_id, name)
        """,
        "ALTER TABLE system_repo DROP COLUMN name",
    ),
]
