"""Repos, modules and system members (MERIDIAN-219): a repo belongs to no system, a module is a
named part of one repo, and a system is a list of modules that a person chooses.

`system_repo` becomes `repo` without `system_id` and `position`; a repo name is unique among all
repos, so a clash gets `-2`, `-3`, the first number that no repo has (the older system keeps the
name). Each document of a repo's
newest scan becomes a `proposed` module that notes the repo's old system; a repo with no document
gets one proposed module with the repo's name. The root document (key `.`, path '') is the one
that the old scan named like its clone folder, the last part of the URL without `.git`; with no
such document, the one named like the repo. At most one per repo; its module takes the repo's
name, as a new scan names it. No system gets a member: that is a person's act.
`repo_scan.facts` is true when the scan kept module facts (no old scan did).

The rollback gives each repo the first system that holds one of its modules, or the system that
one of its modules notes; a repo with neither cannot go back, and the rollback fails.
"""

from yoyo import step

__depends__ = {"0047-no-verb-list"}

steps = [
    step(
        """
        CREATE TABLE module (
            id                 uuid PRIMARY KEY,
            repo_id            uuid NOT NULL REFERENCES system_repo(id) ON DELETE CASCADE,
            name               text NOT NULL CHECK (name <> ''),
            key                text,
            path               text NOT NULL DEFAULT '',
            kind               text CHECK (kind IN ('service', 'library')),
            kind_source        text CHECK (kind_source IN ('scan', 'person')),
            scan_kind          text CHECK (scan_kind IN ('service', 'library')),
            inbound            jsonb,
            state              text NOT NULL
                               CHECK (state IN ('proposed', 'confirmed', 'not_found', 'retired',
                                                'ignored')),
            proposed_system_id uuid REFERENCES system(id) ON DELETE SET NULL,
            seen_at            timestamptz,
            created_at         timestamptz NOT NULL DEFAULT now(),
            UNIQUE (repo_id, key)
        );
        CREATE UNIQUE INDEX module_name ON module (name) WHERE state IN ('confirmed', 'not_found');
        CREATE TABLE system_module (
            system_id uuid REFERENCES system(id) ON DELETE CASCADE,
            module_id uuid REFERENCES module(id) ON DELETE CASCADE,
            PRIMARY KEY (system_id, module_id)
        );
        ALTER TABLE repo_scan ADD COLUMN facts boolean NOT NULL DEFAULT false;
        ALTER TABLE repo_document ADD COLUMN module_id uuid REFERENCES module(id) ON DELETE SET NULL;

        INSERT INTO module (id, repo_id, name, key, path, state, proposed_system_id)
        SELECT gen_random_uuid(), d.repo_id, d.name,
               CASE WHEN d.id = root.id THEN '.' ELSE d.name END,
               CASE WHEN d.id = root.id THEN '' ELSE d.name END,
               'proposed', r.system_id
          FROM repo_document d JOIN system_repo r ON r.id = d.repo_id
          LEFT JOIN LATERAL (
              -- the old scan's clone folder: re.split(r"[/:]", url.rstrip("/"))[-1]
              -- .removesuffix(".git") or "repo"
              SELECT coalesce(nullif(regexp_replace(regexp_replace(rtrim(r.url, '/'),
                                                                   '^.*[/:]', ''),
                                                    '[.]git$', ''), ''), 'repo') AS name
          ) folder ON true
          LEFT JOIN LATERAL (
              SELECT d2.id FROM repo_document d2
               WHERE d2.repo_id = r.id AND d2.name IN (folder.name, r.name)
               ORDER BY d2.name = folder.name DESC LIMIT 1
          ) root ON true;
        UPDATE repo_document d SET module_id = m.id
          FROM module m WHERE m.repo_id = d.repo_id AND m.name = d.name;

        DO $$
        DECLARE r record; n int;
        BEGIN
            FOR r IN
                SELECT id, name FROM (
                    SELECT sr.id, sr.name, s.created_at, s.id AS system_id, sr.position,
                           row_number() OVER (PARTITION BY sr.name
                                              ORDER BY s.created_at, s.id, sr.position) AS k
                      FROM system_repo sr JOIN system s ON s.id = sr.system_id
                ) named
                WHERE k > 1 ORDER BY created_at, system_id, position
            LOOP
                n := 2;
                WHILE EXISTS (SELECT 1 FROM system_repo WHERE name = r.name || '-' || n) LOOP
                    n := n + 1;
                END LOOP;
                UPDATE system_repo SET name = r.name || '-' || n WHERE id = r.id;
            END LOOP;
        END $$;

        UPDATE module m SET name = r.name FROM system_repo r
         WHERE r.id = m.repo_id AND m.key = '.';

        INSERT INTO module (id, repo_id, name, key, path, state, proposed_system_id)
        SELECT gen_random_uuid(), r.id, r.name, NULL, '', 'proposed', r.system_id
          FROM system_repo r
         WHERE NOT EXISTS (SELECT 1 FROM module m WHERE m.repo_id = r.id);

        ALTER TABLE system_repo
            DROP CONSTRAINT system_repo_system_id_url_key,
            DROP CONSTRAINT system_repo_system_id_name_key,
            DROP COLUMN system_id,
            DROP COLUMN position;
        ALTER TABLE system_repo RENAME TO repo;
        ALTER TABLE repo ADD CONSTRAINT repo_name_key UNIQUE (name)
        """,
        """
        ALTER TABLE repo DROP CONSTRAINT repo_name_key;
        ALTER TABLE repo RENAME TO system_repo;
        ALTER TABLE system_repo
            ADD COLUMN system_id uuid REFERENCES system(id) ON DELETE CASCADE,
            ADD COLUMN position int;
        UPDATE system_repo r SET system_id = (
            SELECT coalesce(sm.system_id, m.proposed_system_id)
              FROM module m LEFT JOIN system_module sm ON sm.module_id = m.id
             WHERE m.repo_id = r.id AND coalesce(sm.system_id, m.proposed_system_id) IS NOT NULL
             ORDER BY sm.system_id IS NULL, m.created_at LIMIT 1
        );
        WITH numbered AS (
            SELECT id, row_number() OVER (PARTITION BY system_id ORDER BY name) - 1 AS n
              FROM system_repo
        )
        UPDATE system_repo r SET position = numbered.n FROM numbered WHERE numbered.id = r.id;
        ALTER TABLE system_repo
            ALTER COLUMN system_id SET NOT NULL,
            ALTER COLUMN position SET NOT NULL,
            ADD CONSTRAINT system_repo_system_id_url_key UNIQUE (system_id, url),
            ADD CONSTRAINT system_repo_system_id_name_key UNIQUE (system_id, name);
        ALTER TABLE repo_document DROP COLUMN module_id;
        ALTER TABLE repo_scan DROP COLUMN facts;
        DROP TABLE system_module;
        DROP TABLE module
        """,
    ),
]
