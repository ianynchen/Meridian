"""The meridian schema's first migration set (document-storage §3).

Names are unqualified on purpose: the adapter points yoyo's connection at the target
schema (search_path), so one file serves 'meridian' in production and a scratch schema in
tests. There is no `document.state` and no `block_index`: both are derived.

Identity columns hold an `Actor.as_str()` with a non-empty id: `human:_%` where only a
human may act (saves, ratifications), any actor kind elsewhere.
"""

from yoyo import step

__depends__: set[str] = set()

steps = [
    step(
        """
        CREATE TABLE document (
            id              uuid PRIMARY KEY,
            doc_type        text NOT NULL CHECK (doc_type IN ('prd','frd','blueprint','work_order')),
            stream          text NOT NULL CHECK (stream IN ('requirements','design')),
            parent_id       uuid REFERENCES document(id),
            prefix          text NOT NULL,
            feature_node_id uuid,
            title           text NOT NULL,
            brief_problem   text,
            brief_proposal  text,
            created_by      text NOT NULL CHECK (created_by ~ '^(human|agent|engine):.'),
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            CHECK (doc_type <> 'prd' OR (brief_problem IS NOT NULL AND brief_proposal IS NOT NULL))
        )
        """,
        "DROP TABLE document CASCADE",
    ),
    step(
        """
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
        ALTER TABLE document
            ADD CONSTRAINT document_feature_node_fk
                FOREIGN KEY (feature_node_id) REFERENCES feature_node(id),
            ADD CONSTRAINT document_frd_feature_node
                CHECK (doc_type <> 'frd' OR feature_node_id IS NOT NULL)
        """,
        "ALTER TABLE document DROP CONSTRAINT document_frd_feature_node;"
        " ALTER TABLE document DROP CONSTRAINT document_feature_node_fk;"
        " DROP TABLE feature_node CASCADE",
    ),
    step(
        """
        CREATE TABLE revision (
            id                  uuid PRIMARY KEY,
            document_id         uuid NOT NULL REFERENCES document(id),
            seq                 int  NOT NULL,
            content             jsonb NOT NULL,
            content_hash        text NOT NULL,
            declaration_version int  NOT NULL,
            saved_by            text NOT NULL CHECK (saved_by LIKE 'human:_%'),
            created_at          timestamptz NOT NULL DEFAULT now(),
            UNIQUE (document_id, seq)
        )
        """,
        "DROP TABLE revision CASCADE",
    ),
    step(
        """
        CREATE TABLE proposal (
            id               uuid PRIMARY KEY,
            document_id      uuid NOT NULL REFERENCES document(id),
            base_revision_id uuid REFERENCES revision(id),
            content          jsonb NOT NULL,
            change_list      jsonb,
            authored_by      text NOT NULL CHECK (authored_by ~ '^(human|agent|engine):.'),
            state            text NOT NULL DEFAULT 'live'
                             CHECK (state IN ('live','superseded','rejected','saved')),
            state_reason     text,
            saved_revision_id uuid REFERENCES revision(id),
            created_at       timestamptz NOT NULL DEFAULT now(),
            decided_at       timestamptz,
            CHECK (state <> 'rejected' OR state_reason IS NOT NULL),
            CHECK ((state = 'saved') = (saved_revision_id IS NOT NULL))
        );
        CREATE UNIQUE INDEX proposal_one_live_idx ON proposal (document_id) WHERE state = 'live'
        """,
        "DROP TABLE proposal CASCADE",
    ),
    step(
        """
        CREATE TABLE thread (
            id                  uuid PRIMARY KEY,
            document_id         uuid NOT NULL REFERENCES document(id),
            block_id            text NOT NULL,
            kind                text NOT NULL CHECK (kind IN
                ('comment','finding','recommendation','question','assumption','confirmation')),
            severity            text CHECK (severity IN ('blocking','major','advisory')),
            class               text,
            raised_against      text,
            state               text NOT NULL DEFAULT 'open' CHECK (state IN
                ('open','accepted','rejected','edited','answered','addressed','withdrawn','deferred')),
            state_reason        text,
            raised_on_proposal  uuid REFERENCES proposal(id),
            raised_on_revision  uuid REFERENCES revision(id),
            decided_on_revision uuid REFERENCES revision(id),
            anchor_meta         jsonb,
            created_at          timestamptz NOT NULL DEFAULT now(),
            CHECK (state = 'open' OR state_reason IS NOT NULL),
            CHECK ((kind = 'comment') = (severity IS NULL))
        );
        CREATE TABLE thread_message (
            id         uuid PRIMARY KEY,
            thread_id  uuid NOT NULL REFERENCES thread(id) ON DELETE CASCADE,
            body       text NOT NULL,
            author     text NOT NULL CHECK (author ~ '^(human|agent|engine):.'),
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX thread_open_idx ON thread (document_id) WHERE state = 'open'
        """,
        "DROP TABLE thread_message; DROP TABLE thread CASCADE",
    ),
    step(
        # spec §6: a review the agent owes; ratification waits while any is incomplete.
        # Only Meridian's engine records completion, never the agent or the operator.
        """
        CREATE TABLE review_request (
            id           uuid PRIMARY KEY,
            document_id  uuid NOT NULL REFERENCES document(id),
            revision_id  uuid NOT NULL REFERENCES revision(id),
            reason       text NOT NULL CHECK (reason IN ('save','rejection')),
            thread_id    uuid REFERENCES thread(id),
            requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            completed_at timestamptz,
            completed_by text CHECK (completed_by LIKE 'engine:_%'),
            CHECK ((completed_at IS NULL) = (completed_by IS NULL)),
            CHECK ((reason = 'rejection') = (thread_id IS NOT NULL))
        );
        CREATE INDEX review_request_open_idx ON review_request (document_id)
            WHERE completed_at IS NULL
        """,
        "DROP TABLE review_request",
    ),
    step(
        """
        CREATE TABLE ratification (
            id                      uuid PRIMARY KEY,
            seq                     bigserial NOT NULL UNIQUE,
            document_id             uuid NOT NULL REFERENCES document(id),
            revision_id             uuid NOT NULL REFERENCES revision(id),
            content_hash            text NOT NULL,
            ratified_by             text NOT NULL CHECK (ratified_by LIKE 'human:_%'),
            ratified_at             timestamptz NOT NULL DEFAULT now(),
            items_snapshot          jsonb NOT NULL,
            parent_ratification_id  uuid REFERENCES ratification(id)
        );
        CREATE INDEX ratification_document_idx ON ratification (document_id, seq);
        CREATE TABLE outbox (
            id          bigserial PRIMARY KEY,
            event_kind  text NOT NULL,
            document_id uuid NOT NULL REFERENCES document(id),
            revision_id uuid NOT NULL REFERENCES revision(id),
            occurred_at timestamptz NOT NULL,
            payload     jsonb NOT NULL,
            drained_at  timestamptz
        );
        CREATE INDEX outbox_pending_idx ON outbox (id) WHERE drained_at IS NULL
        """,
        "DROP TABLE outbox; DROP TABLE ratification CASCADE",
    ),
    step(
        """
        CREATE VIEW document_state AS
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
        """,
        "DROP VIEW document_state",
    ),
]
