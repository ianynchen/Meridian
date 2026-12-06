"""The integration plan: the second child type of a TDD, one for each TDD.

`document.doc_type` allows 'integration-plan'; a partial unique index keeps one per TDD. The
rollback's CHECK is `NOT VALID`, as in 0026, so a database that holds one can still roll back.
"""

from yoyo import step

__depends__ = {"0031-work-queue"}

OLD = "'prd','frd','tdd','low-level-tdd','plan','work_order'"
NEW = "'prd','frd','tdd','low-level-tdd','plan','integration-plan','work_order'"


def _recreate_doc_type_check(types: str, tail: str = "") -> str:
    return (
        "ALTER TABLE document DROP CONSTRAINT document_doc_type_check"
        f"; ALTER TABLE document ADD CONSTRAINT document_doc_type_check"
        f" CHECK (doc_type IN ({types})){tail}"
    )


steps = [
    step(
        _recreate_doc_type_check(NEW)
        + "; CREATE UNIQUE INDEX document_one_integration_plan ON document (parent_id)"
        " WHERE doc_type = 'integration-plan'",
        "DROP INDEX document_one_integration_plan; " + _recreate_doc_type_check(OLD, " NOT VALID"),
    ),
]
