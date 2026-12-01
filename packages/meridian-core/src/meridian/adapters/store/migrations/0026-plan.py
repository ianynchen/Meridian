"""The plan (docs/components/plan.md): the child of a low-level TDD.

`document.doc_type` allows 'plan'. The rollback's CHECK is `NOT VALID`, as in 0011, so a
database that holds a plan can still roll back.
"""

from yoyo import step

__depends__ = {"0024-revision-owner-brief", "0025-thread-order"}


def _recreate_doc_type_check(types: str, tail: str = "") -> str:
    return (
        "ALTER TABLE document DROP CONSTRAINT document_doc_type_check"
        f"; ALTER TABLE document ADD CONSTRAINT document_doc_type_check"
        f" CHECK (doc_type IN ({types})){tail}"
    )


steps = [
    step(
        _recreate_doc_type_check("'prd','frd','tdd','low-level-tdd','plan','work_order'"),
        _recreate_doc_type_check("'prd','frd','tdd','low-level-tdd','work_order'", " NOT VALID"),
    ),
]
