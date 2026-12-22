"""The checks of one batch answer of the pin pass (MERIDIAN-234). Pure functions: they turn the
agent's answer into proposals, or into the problems that the repair turn names."""

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from meridian.application.decisions.model import ScopeEntry
from meridian.application.domains.model import name_problem
from meridian.application.ports import NewDomain, ScopeProposal


@dataclass(frozen=True)
class PinAnswer:
    """One decision of the agent's answer, as written."""

    id: str
    systems: tuple[str, ...]  # names
    modules: tuple[str, ...]  # names
    domain: str  # a registered name, or "" with new_domain
    new_domain: NewDomain | None
    reason: str


def _ids(names: Sequence[str], kind: str, entries: Sequence[ScopeEntry]) -> list[UUID] | str:
    found = {e.name: e.id for e in entries if e.kind == kind}
    for name in names:
        if name not in found:
            return f"`{name}` is not a {kind}"
    return list(dict.fromkeys(found[n] for n in names))


def check(
    answers: Sequence[PinAnswer],
    wanted: Collection[UUID],
    entries: Sequence[ScopeEntry],
    domains: Collection[str],
) -> dict[UUID, tuple[ScopeProposal, NewDomain | None]] | list[str]:
    """The proposals by decision id, or the problems as sentences for the repair turn: an id
    that was not sent, a decision with no answer or two, a name that is no system or module, a
    domain that is not registered, both or none of domain / new_domain, an empty reason."""
    problems: list[str] = []
    made: dict[UUID, tuple[ScopeProposal, NewDomain | None]] = {}
    seen: Counter[UUID] = Counter()
    for a in answers:
        try:
            did = UUID(a.id)
        except ValueError:
            did = None
        if did is None or did not in wanted:
            problems.append(f"`{a.id}` is not an id of a decision that was sent")
            continue
        seen[did] += 1
        if seen[did] > 1:
            continue
        found: list[str] = []
        systems = _ids(a.systems, "system", entries)
        modules = _ids(a.modules, "module", entries)
        found += [x for x in (systems, modules) if isinstance(x, str)]
        if a.domain and a.new_domain:
            found.append("give `domain` or `new_domain`, not both")
        elif a.domain and a.domain not in domains:
            found.append(f"the domain `{a.domain}` is not registered")
        elif not a.domain and a.new_domain is None:
            found.append("give a `domain` from the list, or a `new_domain`")
        elif a.new_domain is not None and (
            why := name_problem(a.new_domain.name, domains)
            if isinstance(a.new_domain.name, str)  # the answer is JSON: a number can be here
            else "bad"
        ):
            name = a.new_domain.name
            found.append(
                f"the new domain name `{name}` is not valid: use lowercase letters, digits and `-`"
                if why == "bad"
                else f"the domain `{name}` is registered already: use it as `domain`"
            )
        if not a.reason.strip():
            found.append("the reason is empty")
        problems += [f"decision {did}: {p}" for p in found]
        if not found and not isinstance(systems, str) and not isinstance(modules, str):
            domain = a.domain or (a.new_domain.name if a.new_domain else "")
            made[did] = (
                ScopeProposal(
                    tuple(systems), tuple(modules), "new", None, None, domain, a.reason.strip()
                ),
                a.new_domain,
            )
    for did in sorted(set(wanted) - set(seen), key=str):
        problems.append(f"decision {did} has no answer")
    problems += [f"decision {did} has two answers" for did, n in seen.items() if n > 1]
    return problems or made
