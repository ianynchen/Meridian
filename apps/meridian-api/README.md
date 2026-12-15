# meridian-api

Meridian's HTTP adapter (ARCHITECTURE §6): the FastAPI application with the REST
routes of the documents, settings, systems, tickets and the development stage.
`meridian serve` runs it.

Not built yet: the MCP surface and the mount of `binnacle-router`
(`make_router(binnacle=…, get_actor=…)`). Deployment binds this process to local-only connections, so the Node tier is the sole
ingress (DEC-0009 rule 1).
