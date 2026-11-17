"""One TDD per FRD, and the `describe` verb (TDD slice 1).

`document_one_tdd` says an FRD has at most one TDD. The `agent_run.verb` CHECK (unnamed in
0003) is found in `pg_constraint` by what it checks (`verb = ANY (...)`) and recreated with
'describe'. The rollback's CHECK is `NOT VALID`, so a database that holds a `describe` run
can still roll back.
"""

from yoyo import step

__depends__ = {"0006-parent-changed"}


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


_OLD = "'draft','revise','review','extract','detail'"

steps = [
    step(
        "CREATE UNIQUE INDEX document_one_tdd ON document (parent_id) WHERE doc_type = 'tdd'",
        "DROP INDEX document_one_tdd",
    ),
    step(
        _recreate_verb_check(_OLD + ",'describe'"),
        _recreate_verb_check(_OLD, " NOT VALID"),
    ),
]
