"""The versions of a prompt (MERIDIAN-260). `improvements.base_texts` has the files that the
improvement was made for; until now each one started from the files, so an old row gets its
`start_texts`. An approved improvement has the next `version`. The newest row of `prompt_choices`
says which text is in use; a NULL `improvement_id` is the file."""

from yoyo import step

__depends__ = {"0056-improvement"}

steps = [
    step(
        """
        ALTER TABLE improvements
            ADD COLUMN base_texts      jsonb,
            ADD COLUMN decision        text CHECK (decision IN ('approved','refused')),
            ADD COLUMN decided_by      text,
            ADD COLUMN decided_at      timestamptz,
            ADD COLUMN decision_reason text,
            ADD COLUMN version         int,
            ADD CONSTRAINT improvements_approved_version
                CHECK ((version IS NOT NULL) = (decision IS NOT DISTINCT FROM 'approved'));
        UPDATE improvements SET base_texts = start_texts;
        ALTER TABLE improvements ALTER COLUMN base_texts SET NOT NULL;
        CREATE UNIQUE INDEX improvements_version ON improvements (prompt, version)
        """,
        """
        ALTER TABLE improvements
            DROP COLUMN base_texts, DROP COLUMN decision, DROP COLUMN decided_by,
            DROP COLUMN decided_at, DROP COLUMN decision_reason, DROP COLUMN version
        """,
    ),
    step(
        """
        CREATE TABLE prompt_choices (
            id             bigserial PRIMARY KEY,
            prompt         text NOT NULL,
            improvement_id uuid REFERENCES improvements(id),
            chosen_by      text NOT NULL,
            chosen_at      timestamptz NOT NULL
        )
        """,
        "DROP TABLE prompt_choices",
    ),
]
