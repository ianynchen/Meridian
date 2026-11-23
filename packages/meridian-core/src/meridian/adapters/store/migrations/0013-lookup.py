"""The `lookup` verb (web lookups, slice 3).

The `agent_run.verb` CHECK is recreated with 'lookup', as 0010 did for
'decisions'. The rollback's CHECK is `NOT VALID`, so a database that holds one of these runs
can still roll back.
"""

from yoyo import step

__depends__ = {"0012-low-level-design"}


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


_OLD = (
    "'draft','revise','review','extract','detail','describe','options','design',"
    "'design-details','decisions','low-level-design'"
)

steps = [
    step(
        _recreate_verb_check(_OLD + ",'lookup'"),
        _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
