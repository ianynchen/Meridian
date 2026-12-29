"""The project record (MERIDIAN-277): `project` is what a person set for a root PRD, and
`project_dependency` the pairs "this project needs that one". A project with no row has no system
chosen and no mark. `ticket_link.done_at`: when the ticket was seen done."""

from yoyo import step

__depends__ = {"0057-prompt-versions"}

steps = [
    step(
        """
        CREATE TABLE project (
            document_id uuid PRIMARY KEY REFERENCES document(id) ON DELETE CASCADE,
            system_id   uuid REFERENCES system(id) ON DELETE SET NULL,
            mark        text CHECK (mark IN ('done','stopped')),
            marked_by   text,
            marked_at   timestamptz,
            CHECK (num_nulls(mark, marked_by, marked_at) IN (0, 3))
        );
        CREATE TABLE project_dependency (
            project_id uuid NOT NULL REFERENCES document(id) ON DELETE CASCADE,
            needs_id   uuid NOT NULL REFERENCES document(id) ON DELETE CASCADE,
            PRIMARY KEY (project_id, needs_id),
            CHECK (project_id <> needs_id)
        )
        """,
        "DROP TABLE project_dependency; DROP TABLE project",
    ),
    step(
        "ALTER TABLE ticket_link ADD COLUMN done_at timestamptz",
        "ALTER TABLE ticket_link DROP COLUMN done_at",
    ),
]
