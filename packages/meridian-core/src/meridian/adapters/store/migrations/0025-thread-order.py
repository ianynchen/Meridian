"""Threads raised in one transaction keep their order.

`thread.created_at` takes `clock_timestamp()`, as 0004 gave `thread_message.created_at`:
`now()` is the transaction time, so a composite write (a review run raising several items)
gave every thread the same timestamp, and the reads' `ORDER BY created_at, id` fell back to
the random uuid tiebreak.
"""

from yoyo import step

__depends__ = {"0013-lookup"}

steps = [
    step(
        "ALTER TABLE thread ALTER COLUMN created_at SET DEFAULT clock_timestamp()",
        "ALTER TABLE thread ALTER COLUMN created_at SET DEFAULT now()",
    ),
]
