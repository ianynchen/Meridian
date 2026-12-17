"""Write the OpenAPI document the portal's types are generated from.

    python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json

Deterministic (sorted keys, trailing newline); a test compares the committed file with
a fresh dump. The dump needs no store: it builds the app around placeholders and only
reads its schema.
"""

import json

from meridian.adapters.api.app import make_app
from meridian.adapters.api.documents import AppDeps


def dump() -> str:
    """The document as text. Built from an app with every route, so it is the full one."""
    return json.dumps(make_app(_schema_only_deps()).openapi(), indent=2, sort_keys=True) + "\n"


def _schema_only_deps() -> AppDeps:
    # Routes are registered at build time and read nothing from the deps until a request
    # arrives, so None stands in for each collaborator.
    return AppDeps(None, None, None, None, "", None)  # type: ignore[arg-type]


if __name__ == "__main__":
    print(dump(), end="")
