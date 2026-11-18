"""The `design` and `design-details` verbs (TDD slice 3).

The `agent_run.verb` CHECK is recreated with 'design' and 'design-details', as 0008 did for
'options'. The rollback's CHECK is `NOT VALID`, so a database that holds one of these runs
can still roll back.
"""

from yoyo import step

__depends__ = {"0008-options"}


def _recreate_verb_check(verbs: str, tail: str = "") -> str:
    return f"""
    DO $$
    DECLARE c record;
    BEGIN
        FOR c IN
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'agent_run'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%verb = ANY%'
        LOOP
            EXECUTE format('ALTER TABLE agent_run DROP CONSTRAINT %I', c.conname);
        END LOOP;
    END $$;
    ALTER TABLE agent_run ADD CONSTRAINT agent_run_verb_check CHECK (verb IN ({verbs})){tail}
    """


_OLD = "'draft','revise','review','extract','detail','describe','options'"

steps = [
    step(
        _recreate_verb_check(_OLD + ",'design','design-details'"),
        _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
