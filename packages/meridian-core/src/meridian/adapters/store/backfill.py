"""The data step of migration 0011: each stored revision's item hashes and cites."""

from functools import cache
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from meridian.application.docmodel import cite_ids, load_declaration
from meridian.domain.authoring import StoredContent, item_hashes


def backfill_revisions(conn: Connection[Any]) -> None:
    """Write `item_hashes` and `cites` on every revision of the schema first on the
    search_path, with the save path's functions: each revision under its own declaration
    version, the type from its document. `conn` is sync (yoyo gives the migration's own);
    the caller commits."""
    declaration_of = cache(load_declaration)
    rows = conn.execute(
        "SELECT r.id, r.content, r.declaration_version, d.doc_type"
        " FROM revision r JOIN document d ON d.id = r.document_id"
    ).fetchall()
    for revision_id, content, version, doc_type in rows:
        declaration = declaration_of(version)
        stored = StoredContent.model_validate(content)
        conn.execute(
            "UPDATE revision SET item_hashes = %s, cites = %s WHERE id = %s",
            (
                Jsonb(item_hashes(stored, declaration.normalization)),
                Jsonb(cite_ids(declaration, declaration.document_type(doc_type), stored)),
                revision_id,
            ),
        )
