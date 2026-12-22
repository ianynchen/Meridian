# Task 3 report
Built: ScopeChanger.change(..., domain=None); ScopeIn.domain; route passes it. Still one record_long_term; UnknownDomain from it -> BadPromotion("The domain is not registered."). "applies now" refusal only when scope AND domain unchanged.
Red: core test_decisions_rescope.py 3 failed (TypeError unexpected kwarg 'domain'), 11 passed; API test_decisions_pages.py 1 failed (detail was "The decision applies to this now."), 3 passed.
Green: core rescope 14 passed; whole API suite 246 passed in 142s. mypy (core, api), ruff check, lint-imports (7 kept), web typecheck clean. openapi.json regenerated (365353 bytes) and types generated.
Files: rescope.py, schemas.py, decisions.py, openapi.json, src/lib/generated/api.d.ts, test_decisions_rescope.py, test_decisions_pages.py.
Concerns: none.
