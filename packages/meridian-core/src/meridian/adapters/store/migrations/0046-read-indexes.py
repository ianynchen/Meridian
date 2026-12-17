"""An index for each read of one document or one run that had none (MERIDIAN-202).

The partial indexes (`thread_open_idx`, `agent_run_lock`, ...) serve only the open, running or
waiting rows. The pages also read all rows of a document, and each such read scanned the rows
of all documents. `evidence_check_place` goes: no query filters by `remote` and `path`.
"""

from yoyo import step

__depends__ = {"0045-dev-asked"}

steps = [
    step(f"CREATE INDEX {name} ON {on}", f"DROP INDEX {name}")
    for name, on in (
        ("thread_document_idx", "thread (document_id, created_at, id)"),
        ("thread_message_thread_idx", "thread_message (thread_id)"),
        ("agent_run_document_idx", "agent_run (document_id, started_at)"),
        ("review_request_document_idx", "review_request (document_id, requested_at, id)"),
        ("suggestion_document_idx", "suggestion (document_id)"),
        ("evidence_check_run_idx", "evidence_check (run_id)"),
        ("dev_run_tdd_idx", "dev_run (tdd_id, created_at, id)"),
    )
] + [
    step(
        "DROP INDEX evidence_check_place",
        "CREATE INDEX evidence_check_place ON evidence_check (remote, path)",
    ),
]
