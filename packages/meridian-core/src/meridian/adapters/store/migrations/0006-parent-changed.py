"""A child is draft while its parent is draft (DEC-0016; journey §7).

`document_state` gains condition 3: when the latest ratification pins a parent ratification,
that parent ratification must also cover the parent's latest revision, so a parent save makes
the child draft at once. `review_request.reason` gains `parent_changed`. The rollback's CHECK is
`NOT VALID`, so a database that holds a `parent_changed` request can still roll back.
"""

from yoyo import step

__depends__ = {"0005-one-frd"}

_VIEW = """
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

# The 0001/0004 definition: conditions 1 and 2 only (same columns, so REPLACE is valid).
_OLD_VIEW = """
CREATE OR REPLACE VIEW document_state AS
SELECT d.id AS document_id,
       CASE WHEN lrat.id IS NOT NULL
                 AND lrat.revision_id = lrev.id
                 AND (lrat.parent_ratification_id IS NULL
                      OR lrat.parent_ratification_id = plat.id)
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
    SELECT id FROM ratification
    WHERE document_id = (SELECT document_id FROM ratification
                         WHERE id = lrat.parent_ratification_id)
    ORDER BY seq DESC LIMIT 1
) plat ON true
"""

steps = [
    step(_VIEW, _OLD_VIEW),
    step(
        "ALTER TABLE review_request DROP CONSTRAINT review_request_reason_check"
        "; ALTER TABLE review_request ADD CONSTRAINT review_request_reason_check"
        " CHECK (reason IN ('save','rejection','deferral','requested','parent_changed'))",
        "ALTER TABLE review_request DROP CONSTRAINT review_request_reason_check"
        "; ALTER TABLE review_request ADD CONSTRAINT review_request_reason_check"
        " CHECK (reason IN ('save','rejection','deferral','requested')) NOT VALID",
    ),
]
