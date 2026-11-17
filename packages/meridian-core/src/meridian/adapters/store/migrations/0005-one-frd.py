"""One FRD per PRD (DEC-0021).

The feature-node table and `document.feature_node_id` go; the FRD is now the PRD's only
child of type 'frd', and a unique index says so. The rollback restores the empty table and
the column; its FRD check is `NOT VALID`, so a database that holds an FRD can still roll back.
"""

from yoyo import step

__depends__ = {"0004-suggestions-and-balance"}

steps = [
    step(
        """
        ALTER TABLE document DROP CONSTRAINT document_frd_feature_node;
        ALTER TABLE document DROP CONSTRAINT document_feature_node_fk;
        ALTER TABLE document DROP COLUMN feature_node_id;
        DROP TABLE feature_node;
        CREATE UNIQUE INDEX document_one_frd ON document (parent_id) WHERE doc_type = 'frd'
        """,
        """
        DROP INDEX document_one_frd;
        CREATE TABLE feature_node (
            id            uuid PRIMARY KEY,
            prd_id        uuid NOT NULL REFERENCES document(id),
            name          text NOT NULL,
            ordinal       int  NOT NULL,
            state         text NOT NULL CHECK (state IN ('proposed','accepted','rejected')),
            proposed_by   text NOT NULL,
            confirmed_by  text,
            confirmed_at  timestamptz,
            derived_from  jsonb NOT NULL,
            origin        text NOT NULL CHECK (origin IN ('extracted','split','merged','manual')),
            predecessor   uuid[] NOT NULL DEFAULT '{}',
            CHECK (state <> 'accepted' OR confirmed_by IS NOT NULL)
        );
        CREATE INDEX feature_node_prd_idx ON feature_node (prd_id, ordinal);
        ALTER TABLE document ADD COLUMN feature_node_id uuid;
        ALTER TABLE document
            ADD CONSTRAINT document_feature_node_fk
                FOREIGN KEY (feature_node_id) REFERENCES feature_node(id),
            ADD CONSTRAINT document_frd_feature_node
                CHECK (doc_type <> 'frd' OR feature_node_id IS NOT NULL) NOT VALID
        """,
    ),
]
