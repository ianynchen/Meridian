"""The `research-skip` verb (docs/components/research.md §4.5): the run that checks whether a
PRD needs research.

The `agent_run.verb` CHECK is recreated with 'research-skip', as 0029 did for 'research'. The
rollback's CHECK is `NOT VALID`, so a database that holds one of these runs can still roll back.
"""

from yoyo import step

__depends__ = {"0029-research-verb"}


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
    "'design-details','decisions','low-level-design','lookup','builder','consistency','plan','plan-fix','research'"
)

steps = [
    step(
        _recreate_verb_check(_OLD + ",'research-skip'"),
        _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
