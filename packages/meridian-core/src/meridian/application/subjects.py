"""What pins a Binnacle decision: a system or a module that it names as a subject."""

from typing import Final

from binnacle_core import Decision, Ref

SYSTEM_KIND: Final = "system"
MODULE_KIND: Final = "module"


def is_subject(r: Ref) -> bool:
    return r.role == "subject" and r.kind in (SYSTEM_KIND, MODULE_KIND)


def is_pinned(d: Decision) -> bool:
    """The decision names a system or a module as a subject. The one place of this rule."""
    return any(is_subject(r) for r in d.refs)
