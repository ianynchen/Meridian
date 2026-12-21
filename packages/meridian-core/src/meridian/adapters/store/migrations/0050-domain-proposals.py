"""Domain proposals (MERIDIAN-220): a proposal for a new Binnacle decision domain, with the
short-term decisions that asked for it. One open proposal for each name (case-blind). A
`decision_id` is a decision in Binnacle: no foreign key reaches it.

The rollback drops both tables.
"""

from yoyo import step

__depends__ = {"0049-planned"}

steps = [
    step(
        """
        CREATE TABLE domain_proposal (
            id          uuid PRIMARY KEY,
            name        text NOT NULL,
            definition  text NOT NULL,
            reason      text NOT NULL,
            state       text NOT NULL DEFAULT 'open'
                CHECK (state IN ('open', 'approved', 'replaced')),
            domain      text,
            created_at  timestamptz NOT NULL DEFAULT now(),
            settled_at  timestamptz
        );
        CREATE UNIQUE INDEX domain_proposal_open_name ON domain_proposal (lower(name))
            WHERE state = 'open';
        CREATE TABLE domain_proposal_decision (
            decision_id uuid PRIMARY KEY,
            proposal_id uuid NOT NULL REFERENCES domain_proposal (id),
            added_at    timestamptz NOT NULL DEFAULT now()
        )
        """,
        """
        DROP TABLE domain_proposal_decision;
        DROP TABLE domain_proposal
        """,
    ),
]
