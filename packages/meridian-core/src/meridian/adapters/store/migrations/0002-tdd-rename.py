"""Blueprint is renamed TDD (DEC-0013): `document.doc_type` allows 'tdd', not 'blueprint'.

0001's CHECK is unnamed, so its generated name is not relied on: the constraint is found
in `pg_constraint` by what it checks (`doc_type = ANY (...)`; the other CHECKs that mention
doc_type use `<>`). Existing 'blueprint' rows become 'tdd'.
"""

from yoyo import step

__depends__ = {"0001-authoring"}

_DROP_DOC_TYPE_CHECK = """
    DO $$
    DECLARE c record;
    BEGIN
        FOR c IN
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'document'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%doc_type = ANY%'
        LOOP
            EXECUTE format('ALTER TABLE document DROP CONSTRAINT %I', c.conname);
        END LOOP;
    END $$
"""

steps = [
    step(
        _DROP_DOC_TYPE_CHECK
        + "; UPDATE document SET doc_type = 'tdd' WHERE doc_type = 'blueprint'"
        + "; ALTER TABLE document ADD CONSTRAINT document_doc_type_check"
        + " CHECK (doc_type IN ('prd','frd','tdd','work_order'))",
        _DROP_DOC_TYPE_CHECK
        + "; UPDATE document SET doc_type = 'blueprint' WHERE doc_type = 'tdd'"
        + "; ALTER TABLE document ADD CONSTRAINT document_doc_type_check"
        + " CHECK (doc_type IN ('prd','frd','blueprint','work_order'))",
    ),
]
