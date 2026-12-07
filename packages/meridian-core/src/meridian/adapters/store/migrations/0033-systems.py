"""Systems (MERIDIAN-139): a system is a set of Git repos; each repo is scanned by Sextant.

`repo_scan` is one row for each scan; a partial unique index allows one queued or running scan
for each repo. `repo_document` holds the documents of the repo's newest successful scan. Only
names and URLs are stored: no secret, no local path.
"""

from yoyo import step

__depends__ = {"0032-integration-plan"}

steps = [
    step(
        """
        CREATE TABLE system (
            id         uuid PRIMARY KEY,
            name       text NOT NULL UNIQUE CHECK (name <> ''),
            issues_url text CHECK (issues_url IS NULL OR issues_url LIKE 'https://%'),
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE system_repo (
            id         uuid PRIMARY KEY,
            system_id  uuid NOT NULL REFERENCES system(id) ON DELETE CASCADE,
            url        text NOT NULL CHECK (url <> ''),
            branch     text NOT NULL DEFAULT 'main',
            issues_url text CHECK (issues_url IS NULL OR issues_url LIKE 'https://%'),
            position   int NOT NULL,
            UNIQUE (system_id, url)
        );
        CREATE TABLE repo_scan (
            id              uuid PRIMARY KEY,
            repo_id         uuid NOT NULL REFERENCES system_repo(id) ON DELETE CASCADE,
            state           text NOT NULL
                            CHECK (state IN ('queued', 'running', 'succeeded', 'failed')),
            commit          text,
            sextant_version text,
            started_at      timestamptz,
            finished_at     timestamptz,
            error           text,
            modules         int,
            enrich          jsonb,
            install_error   text,
            queued_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX repo_scan_active ON repo_scan (repo_id)
            WHERE state IN ('queued', 'running');
        CREATE TABLE repo_document (
            id       uuid PRIMARY KEY,
            repo_id  uuid NOT NULL REFERENCES system_repo(id) ON DELETE CASCADE,
            scan_id  uuid NOT NULL REFERENCES repo_scan(id) ON DELETE CASCADE,
            name     text NOT NULL,
            markdown text NOT NULL,
            position int NOT NULL
        );
        CREATE INDEX repo_document_repo ON repo_document (repo_id, position)
        """,
        "DROP TABLE repo_document; DROP TABLE repo_scan; DROP TABLE system_repo; DROP TABLE system",
    ),
]
