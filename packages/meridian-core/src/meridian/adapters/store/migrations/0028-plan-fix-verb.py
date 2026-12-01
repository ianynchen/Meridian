"""The `plan-fix` verb (docs/components/plan.md §5.5): the run that fixes the blocking
findings of a plan review.

The `agent_run.verb` CHECK is recreated with 'plan-fix', as 0027 did for 'plan'. The
rollback's CHECK is `NOT VALID`, so a database that holds one of these runs can still roll back.
"""

from yoyo import step

__depends__ = {"0027-plan-verb"}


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
    "'design-details','decisions','low-level-design','lookup','builder','consistency','plan'"
)

steps = [
    step(
        _recreate_verb_check(_OLD + ",'plan-fix'"),
        _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
