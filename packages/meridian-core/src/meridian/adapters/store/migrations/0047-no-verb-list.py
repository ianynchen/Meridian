"""The list of verbs leaves the database (MERIDIAN-200): the service refuses an unknown name
before it writes the row, so a new action needs no migration.

The CHECK is found as in 0033. The rollback's CHECK has the names of 0033 and is `NOT VALID`,
so a database that holds a run of a newer action can still roll back.
"""

from yoyo import step

__depends__ = {"0046-read-indexes"}

_OLD = (
    "'draft','revise','review','extract','detail','describe','options','design',"
    "'design-details','decisions','low-level-design','lookup','builder','consistency','plan',"
    "'plan-fix','research','research-skip','system-review'"
)

steps = [
    step(
        """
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
        END $$
        """,
        "ALTER TABLE agent_run ADD CONSTRAINT agent_run_verb_check"
        f" CHECK (verb IN ({_OLD})) NOT VALID",
    ),
]
