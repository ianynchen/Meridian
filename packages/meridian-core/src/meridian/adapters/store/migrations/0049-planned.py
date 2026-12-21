"""Planned systems and modules (MERIDIAN-229): a ratified TDD plans a system and modules that no
repo holds yet. A system has the state `planned` (until a person confirms it); a module may have
no repo (`repo_id` NULL), notes the TDD document that planned it (`planned_by`, a document id)
and the repo it plans (`planned_repo`). `plan_record` says which ratifications Systems has recorded.

The rollback deletes the modules with no repo; a `planned` module (which has a repo) becomes
`confirmed`.
"""

from yoyo import step

__depends__ = {"0048-modules"}

steps = [
    step(
        """
        ALTER TABLE system
            ADD COLUMN state text NOT NULL DEFAULT 'confirmed'
                CHECK (state IN ('confirmed', 'planned')),
            ADD COLUMN planned_by uuid;
        ALTER TABLE module
            ALTER COLUMN repo_id DROP NOT NULL,
            ADD COLUMN planned_by uuid,
            ADD COLUMN planned_repo text;
        ALTER TABLE module DROP CONSTRAINT module_state_check;
        ALTER TABLE module ADD CONSTRAINT module_state_check
            CHECK (state IN ('proposed', 'confirmed', 'not_found', 'retired', 'ignored',
                             'planned'));
        DROP INDEX module_name;
        CREATE UNIQUE INDEX module_name ON module (name)
            WHERE state IN ('confirmed', 'not_found', 'planned');
        CREATE TABLE plan_record (
            ratification_id uuid PRIMARY KEY,
            document_id     uuid NOT NULL,
            entries         int NOT NULL,
            planned_at      timestamptz NOT NULL DEFAULT now()
        )
        """,
        """
        DROP TABLE plan_record;
        DELETE FROM module WHERE repo_id IS NULL;
        UPDATE module SET state = 'confirmed' WHERE state = 'planned';
        DROP INDEX module_name;
        CREATE UNIQUE INDEX module_name ON module (name) WHERE state IN ('confirmed', 'not_found');
        ALTER TABLE module DROP CONSTRAINT module_state_check;
        ALTER TABLE module ADD CONSTRAINT module_state_check
            CHECK (state IN ('proposed', 'confirmed', 'not_found', 'retired', 'ignored'));
        ALTER TABLE module
            DROP COLUMN planned_repo,
            DROP COLUMN planned_by,
            ALTER COLUMN repo_id SET NOT NULL;
        ALTER TABLE system DROP COLUMN planned_by, DROP COLUMN state
        """,
    ),
]
