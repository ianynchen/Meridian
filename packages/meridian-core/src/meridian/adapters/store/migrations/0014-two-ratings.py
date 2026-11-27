"""Two ratings, `blocking` and `advisory` (design-evidence §2a).

Each stored `major` thread becomes `blocking` (both refuse Ratify, so no gate state
changes), then the `thread.severity` CHECK drops `major`. The rollback restores the old
CHECK; a thread that was `major` stays `blocking`.

For a low-level TDD under v13 or v14, an open `major` item becomes `blocking` and so can no
longer be deferred (no such document exists outside test data).
"""

from yoyo import step

__depends__ = {"0013-lookup"}


def _recreate_severity_check(severities: str) -> str:
    return f"""
    DO $$
    DECLARE c record;
    BEGIN
        FOR c IN
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'thread'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%severity = ANY%'
        LOOP
            EXECUTE format('ALTER TABLE thread DROP CONSTRAINT %I', c.conname);
        END LOOP;
    END $$;
    ALTER TABLE thread ADD CONSTRAINT thread_severity_check CHECK (severity IN ({severities}))
    """


steps = [
    step("UPDATE thread SET severity = 'blocking' WHERE severity = 'major'", None),
    step(
        _recreate_severity_check("'blocking','advisory'"),
        _recreate_severity_check("'blocking','major','advisory'"),
    ),
]
