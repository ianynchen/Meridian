"""The tier of a work order in the work queue (MERIDIAN-152): `small`, `standard` or `complex`,
the plan's reason for it, and whether the owner set it. An integration work order has none. A
row made before is `standard` with no reason until the next build of its queue."""

from yoyo import step

__depends__ = {"0036-ticket-link"}

steps = [
    step(
        """
        ALTER TABLE work_queue_entry
            ADD COLUMN tier        text,
            ADD COLUMN tier_reason text,
            ADD COLUMN tier_set    boolean NOT NULL DEFAULT false;
        UPDATE work_queue_entry SET tier = 'standard' WHERE component <> 'integration'
        """,
        """
        ALTER TABLE work_queue_entry
            DROP COLUMN tier, DROP COLUMN tier_reason, DROP COLUMN tier_set
        """,
    ),
]
