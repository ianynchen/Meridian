# meridian-router

Meridian's HTTP adapter (ARCHITECTURE §6): the FastAPI application carrying the
REST and MCP surfaces, and the mount point for `binnacle-router`'s
`make_router(binnacle=…, get_actor=…)`.

Scaffold only. `make_app()` builds an app with a single `/health` endpoint;
there is no REST surface, no MCP surface and no Binnacle mount yet. Deployment
binds this process to local-only connections, so the Node tier is the sole
ingress (DEC-0009 rule 1).
