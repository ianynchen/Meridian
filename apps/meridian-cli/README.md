# meridian-cli

The `meridian` command — the MVP surface (DEC-0008), and an **adapter over the
same application layer** as `meridian-api`, never a second implementation.
Logic that appears here and not in the API is a layering violation to fix
(DEC-0008's revisit trigger).

The commands:

- `meridian serve`: the API, the agent runs and the development stage.
- `meridian decisions lint` and `meridian decisions ingest`: the decision records.
- `meridian docmodel show`: the document-model declaration.

`docs/RUNBOOK.md` describes each one.
