"""The evidence record of a review (design-evidence §1.4 rule 4).

One row per evidence marker per review run: the cite, the commit it was checked at and the
result (`current`: verified before and unchanged; `verified`: read and true now;
`changed-true`: changed since the cite and still true; `finding`, with the finding's item). The index on
(`document_id`, `checked_at`) serves the page's summary; the one on (`remote`, `path`) the
question "a push changed this file: which documents have evidence there?".
"""

from yoyo import step

__depends__ = {"0014-two-ratings"}

steps = [
    step(
        """
        CREATE TABLE evidence_check (
            id             uuid PRIMARY KEY,
            document_id    uuid NOT NULL REFERENCES document(id),
            revision_id    uuid NOT NULL REFERENCES revision(id),
            run_id         uuid NOT NULL REFERENCES agent_run(id),
            evidence       text NOT NULL,
            kind           text NOT NULL CHECK (kind IN ('git','binnacle','sextant')),
            remote         text,
            commit_cited   text,
            path           text,
            lines          int[] CHECK (cardinality(lines) = 2),
            record_id      text,
            commit_checked text,
            result         text NOT NULL CHECK (result IN ('current','verified','changed-true','finding')),
            thread_id      uuid REFERENCES thread(id),
            checked_at     timestamptz NOT NULL DEFAULT now(),
            CHECK ((result = 'finding') OR (thread_id IS NULL))
        );
        CREATE INDEX evidence_check_page ON evidence_check (document_id, checked_at);
        CREATE INDEX evidence_check_place ON evidence_check (remote, path)
        """,
        "DROP TABLE evidence_check",
    ),
]
