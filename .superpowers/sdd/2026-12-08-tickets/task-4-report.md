# Task 4 report: ticket_link storage
Implemented migration 0036-ticket-link (ticket_link keyed by dedupe_key, tdd_id -> document ON DELETE CASCADE like work_queue; ticket_run guard table), TicketLinkRow + TicketStore Protocol in ports.py, store methods in store.py (begin_ticket computes key `<tdd>/<plan>/<wo>@<target>`; ON CONFLICT DO NOTHING then select; start_ticket_run via insert-on-conflict rowcount; clear_ticket_runs for serve start, wired in Task 6).
Tests: tests/integration/test_ticket_store.py (3): same row on repeat begin, state changes, run guard + restart clear.
RED: store.py stashed -> `3 failed` (AttributeError, no begin_ticket etc). GREEN: `withdb.sh uv run pytest packages/meridian-core/tests/integration/test_ticket_store.py -q` -> 3 passed. Full `withdb.sh bash scripts/check.sh` exit 0 (after ruff format/import sort).
Note: the migration was written with the store code before the red run (red proven by stashing store.py).
Files: migrations/0036-ticket-link.py, application/ports.py, adapters/store/store.py, tests/integration/test_ticket_store.py.
