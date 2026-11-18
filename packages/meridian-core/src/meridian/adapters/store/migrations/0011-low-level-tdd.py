"""The low-level TDD (low-level TDD slice 1): one child of a TDD per component.

`document.doc_type` allows 'low-level-tdd'. `document.component` holds the parent item a
per-item child was started from, and `document_one_per_component` allows one child per
item. The rollback's CHECK is `NOT VALID`, so a database that holds a low-level TDD can
still roll back.

`revision.item_hashes` maps each item id to its hash and `revision.cites` lists the parent
items the revision names; a Python step (the only one in these migrations) fills both on
the revisions stored before. `document_state` then gives a low-level TDD its own rule
(DEC-0022 ruling 2): it is ratified when its latest ratification covers its latest revision
and each item it cites has, in the TDD's latest revision, the hash it had in the TDD
revision that ratification pins; a hash missing on either side is a change. Every other
type keeps the 0006 rule.
"""

from yoyo import step

from meridian.adapters.store.backfill import backfill_revisions

__depends__ = {"0010-decisions"}


_VIEW = """
CREATE OR REPLACE VIEW document_state AS
SELECT d.id AS document_id,
       CASE WHEN d.doc_type = 'low-level-tdd' THEN
                CASE WHEN lrat.id IS NOT NULL
                          AND lrat.revision_id = lrev.id
                          AND NOT EXISTS (
                              SELECT 1
                              FROM jsonb_array_elements_text(lrev.cites) AS cited(id)
                              LEFT JOIN revision pinned
                                ON pinned.id = (SELECT revision_id FROM ratification
                                                WHERE id = lrat.parent_ratification_id)
                              WHERE (pinned.item_hashes ->> cited.id) IS NULL
                                 OR (plrev.item_hashes ->> cited.id) IS NULL
                                 OR (pinned.item_hashes ->> cited.id)
                                    <> (plrev.item_hashes ->> cited.id))
                     THEN 'ratified' ELSE 'draft' END
            WHEN lrat.id IS NOT NULL
                 AND lrat.revision_id = lrev.id
                 AND (lrat.parent_ratification_id IS NULL
                      OR (lrat.parent_ratification_id = plat.id
                          AND plat.revision_id = plrev.id))
            THEN 'ratified' ELSE 'draft' END AS state
FROM document d
LEFT JOIN LATERAL (
    SELECT id, cites FROM revision WHERE document_id = d.id ORDER BY seq DESC LIMIT 1
) lrev ON true
LEFT JOIN LATERAL (
    SELECT id, revision_id, parent_ratification_id FROM ratification
    WHERE document_id = d.id ORDER BY seq DESC LIMIT 1
) lrat ON true
LEFT JOIN LATERAL (
    SELECT id, document_id, revision_id FROM ratification
    WHERE document_id = (SELECT document_id FROM ratification
                         WHERE id = lrat.parent_ratification_id)
    ORDER BY seq DESC LIMIT 1
) plat ON true
LEFT JOIN LATERAL (
    SELECT id, item_hashes FROM revision
    WHERE document_id = plat.document_id ORDER BY seq DESC LIMIT 1
) plrev ON true
"""

# The 0006 definition (same columns, so REPLACE is valid).
_OLD_VIEW = """
CREATE OR REPLACE VIEW document_state AS
SELECT d.id AS document_id,
       CASE WHEN lrat.id IS NOT NULL
                 AND lrat.revision_id = lrev.id
                 AND (lrat.parent_ratification_id IS NULL
                      OR (lrat.parent_ratification_id = plat.id
                          AND plat.revision_id = plrev.id))
            THEN 'ratified' ELSE 'draft' END AS state
FROM document d
LEFT JOIN LATERAL (
    SELECT id FROM revision WHERE document_id = d.id ORDER BY seq DESC LIMIT 1
) lrev ON true
LEFT JOIN LATERAL (
    SELECT id, revision_id, parent_ratification_id FROM ratification
    WHERE document_id = d.id ORDER BY seq DESC LIMIT 1
) lrat ON true
LEFT JOIN LATERAL (
    SELECT id, document_id, revision_id FROM ratification
    WHERE document_id = (SELECT document_id FROM ratification
                         WHERE id = lrat.parent_ratification_id)
    ORDER BY seq DESC LIMIT 1
) plat ON true
LEFT JOIN LATERAL (
    SELECT id FROM revision WHERE document_id = plat.document_id ORDER BY seq DESC LIMIT 1
) plrev ON true
"""


def _recreate_doc_type_check(types: str, tail: str = "") -> str:
    return (
        "ALTER TABLE document DROP CONSTRAINT document_doc_type_check"
        f"; ALTER TABLE document ADD CONSTRAINT document_doc_type_check"
        f" CHECK (doc_type IN ({types})){tail}"
    )


steps = [
    step(
        _recreate_doc_type_check("'prd','frd','tdd','low-level-tdd','work_order'"),
        _recreate_doc_type_check("'prd','frd','tdd','work_order'", " NOT VALID"),
    ),
    step(
        "ALTER TABLE document ADD COLUMN component text",
        "ALTER TABLE document DROP COLUMN component",
    ),
    step(
        "CREATE UNIQUE INDEX document_one_per_component ON document (parent_id, component)"
        " WHERE component IS NOT NULL",
        "DROP INDEX document_one_per_component",
    ),
    step(
        "ALTER TABLE revision ADD COLUMN item_hashes jsonb NOT NULL DEFAULT '{}'",
        "ALTER TABLE revision DROP COLUMN item_hashes",
    ),
    step(
        "ALTER TABLE revision ADD COLUMN cites jsonb NOT NULL DEFAULT '[]'",
        "ALTER TABLE revision DROP COLUMN cites",
    ),
    step(backfill_revisions, None),
    step(_VIEW, _OLD_VIEW),
]
