"""The `system-review` verb (the review of all plans of a TDD) and `agent_run.sources`: what
the run read, as a mapping (null for every other run).

The `agent_run.verb` CHECK is recreated with 'system-review', as 0030 did for 'research-skip'.
The rollback's CHECK is `NOT VALID`, so a database that holds one of these runs can still roll back.
"""

from yoyo import step

__depends__ = {"0032-integration-plan"}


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
    "'design-details','decisions','low-level-design','lookup','builder','consistency','plan',"
    "'plan-fix','research','research-skip'"
)

steps = [
    step(
        _recreate_verb_check(_OLD + ",'system-review'")
        + "; ALTER TABLE agent_run ADD COLUMN sources jsonb",
        "ALTER TABLE agent_run DROP COLUMN sources; " + _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
