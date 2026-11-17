"""The `options` verb (TDD slice 2).

The `agent_run.verb` CHECK is recreated with 'options', as 0007 did for 'describe'. The
rollback's CHECK is `NOT VALID`, so a database that holds an `options` run can still roll
back.
"""

from yoyo import step

__depends__ = {"0007-tdd"}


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


_OLD = "'draft','revise','review','extract','detail','describe'"

steps = [
    step(
        _recreate_verb_check(_OLD + ",'options'"),
        _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
