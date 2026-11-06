# meridian-web

Meridian's presentation tier (ARCHITECTURE §6, DEC-0009): a running Next.js
application that **renders and routes**, and nothing else.

Three rules hold it to that, and two of them are checked:

1. Node may authenticate; Python never accepts an asserted actor kind. Not yet
   exercised — there is no authentication here yet.
2. No application logic and no data access: no database driver, no connection
   string, no embedded module. Its only backend dependency is the generated
   OpenAPI client. Checked by
   `packages/meridian-core/tests/architecture/test_package_dependencies.py`.
3. Types are generated, never mirrored. `src/lib/generated/client.ts` is a
   **placeholder** standing in for the generated client; its hand-written
   `Health` type is the defect the generator removes.

The known tension is worth re-reading before adding a page: server components
and server actions that fetch data directly are the framework's idiom and are
exactly what rule 2 forbids. Server-side rendering is permitted; server-side
data access is not.

Scaffold only: one page, one placeholder client module, one test.
