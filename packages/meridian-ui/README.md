# meridian-ui

Meridian's React component library (ARCHITECTURE §6, DEC-0006): the editor,
gate views, and decision and graph views, built as a Vite library so a future
standalone Binnacle or Portolan UI can consume them.

The dependency runs one way only. This package declares no router and no app
shell, and never depends on `meridian-web`; the host injects the API client, and
no component constructs an `Actor`. Those rules are checked by
`packages/meridian-core/tests/architecture/test_package_dependencies.py`, not
left to convention.

Scaffold only: one placeholder component and its test.
