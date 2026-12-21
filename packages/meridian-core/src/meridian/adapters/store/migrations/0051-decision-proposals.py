"""Decision proposals (MERIDIAN-231): the scope and relation the agent proposes for one swept
short-term decision. One row for each decision; a new proposal replaces the old. A `decision_id`
is a decision in Binnacle, and the system, module and target ids are not foreign keys: no key
reaches them.

The rollback drops the table.
"""

from yoyo import step

__depends__ = {"0050-domain-proposals"}

steps = [
    step(
        """
        CREATE TABLE decision_proposal (
            decision_id uuid PRIMARY KEY,
            systems     uuid[] NOT NULL,
            modules     uuid[] NOT NULL,
            relation    text NOT NULL
                CHECK (relation IN ('new', 'replaces', 'partially_replaces', 'supplements')),
            target      uuid,
            part        text,
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """,
        "DROP TABLE decision_proposal",
    ),
]
