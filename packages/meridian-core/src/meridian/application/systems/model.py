"""The Systems model: what Meridian knows of Sextant and the scanned repositories."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class SextantSettings:
    """The `[sextant]` table. `auth is None` means `sextant enrich` is skipped."""

    command: tuple[str, ...]
    auth: Literal["subscription", "api-key"] | None
    model: str | None
    api_key: str | None = field(default=None, repr=False)
