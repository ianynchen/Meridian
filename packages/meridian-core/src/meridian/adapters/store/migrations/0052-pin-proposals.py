"""Pin proposals (MERIDIAN-234): the agent's proposal for an old decision also carries the
decision's domain and one sentence of reason. Both are optional: the sweep sets neither.

The rollback drops both columns.
"""

from yoyo import step

__depends__ = {"0051-decision-proposals"}

steps = [
    step(
        "ALTER TABLE decision_proposal ADD COLUMN domain text, ADD COLUMN reason text",
        "ALTER TABLE decision_proposal DROP COLUMN domain, DROP COLUMN reason",
    ),
]
