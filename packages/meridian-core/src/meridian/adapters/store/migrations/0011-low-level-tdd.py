"""The low-level TDD (low-level TDD slice 1): one child of a TDD per component.

`document.doc_type` allows 'low-level-tdd'. `document.component` holds the parent item a
per-item child was started from, and `document_one_per_component` allows one child per
item. The rollback's CHECK is `NOT VALID`, so a database that holds a low-level TDD can
still roll back.
"""

from yoyo import step

__depends__ = {"0010-decisions"}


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
]
