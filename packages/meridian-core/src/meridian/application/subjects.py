"""The subjects of a Binnacle decision that Meridian gives a meaning: what pins it, and who reads
it."""

from typing import Final, Literal

from binnacle_core import Decision, Ref

SYSTEM_KIND: Final = "system"
MODULE_KIND: Final = "module"
EVERYTHING_KIND: Final = "everything"
WORK_KIND: Final = "work"

Work = Literal["design", "code"]
BOTH: Final[frozenset[Work]] = frozenset({"design", "code"})


def is_subject(r: Ref) -> bool:
    return r.role == "subject" and r.kind in (SYSTEM_KIND, MODULE_KIND)


def is_everything(r: Ref) -> bool:
    return r.role == "subject" and r.kind == EVERYTHING_KIND


def _is_work(r: Ref) -> bool:
    return r.role == "subject" and r.kind == WORK_KIND


def is_declared(r: Ref) -> bool:
    """A person declares it with the decision: what it applies to, or who reads it."""
    return is_subject(r) or is_everything(r) or _is_work(r)


def is_pinned(d: Decision) -> bool:
    """The decision names a system, a module or everything. The one place of this rule."""
    return any(is_subject(r) or is_everything(r) for r in d.refs)


def readers_of(d: Decision) -> frozenset[Work]:
    """The kinds of work that read the decision; it names none: both."""
    named = {r.identifier for r in d.refs if _is_work(r)}
    return frozenset(w for w in BOTH if w in named) or BOTH
