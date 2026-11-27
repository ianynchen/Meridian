"""The item an answer run answers, on each `agent_run` row (design-review-loop §1): the run
sees a slice of the document around that item. Other runs, and old rows, have none."""

from yoyo import step

__depends__ = {"0017-evidence-block-hash"}

steps = [
    step(
        "ALTER TABLE agent_run ADD COLUMN item_id uuid REFERENCES thread(id)",
        "ALTER TABLE agent_run DROP COLUMN item_id",
    ),
]
