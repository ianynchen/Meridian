"""Supersession-graph checks and the stale-citation rule.

Pure: each check takes a `Corpus` and returns findings; none raises. References to
records absent from the corpus are skipped -- `resolve_references` reports those -- so
every check is safe to run on a corpus that failed resolution.

Ordering is explicit. Each check builds its findings and sorts them by a stated key, so
the output does not depend on traversal incidentals. `ALL_GRAPH_CHECKS` fixes the order
the checks themselves run in.

Finding codes: `asymmetric-supersession`, `status-inconsistent`, `supersession-cycle`,
`stale-citation`.
"""

from collections.abc import Callable

from meridian.domain.corpus import Corpus
from meridian.domain.decisions import Citation, DecisionRecord, Finding, GlobalId, Status


def _key(gid: GlobalId) -> str:
    return str(gid)


def check_supersession_symmetry(corpus: Corpus) -> list[Finding]:
    """`A.supersedes` has B iff `B.superseded_by` has A. Either side missing is a finding.

    The finding's subject is the record whose declaration is missing the counterpart.
    Sorted by (subject, missing field, other id).
    """
    found: list[tuple[tuple[str, int, str], Finding]] = []
    for a in corpus.records.values():
        for b_id in a.supersedes:
            b = corpus.get(b_id)
            if b is not None and a.id not in b.superseded_by:
                found.append(
                    (
                        (_key(b.id), 0, _key(a.id)),
                        Finding(
                            "asymmetric-supersession",
                            "error",
                            b.id,
                            f"{a.id} supersedes {b.id}, but {b.id} superseded_by does not list {a.id}",
                            b.origin,
                        ),
                    )
                )
        for b_id in a.superseded_by:
            b = corpus.get(b_id)
            if b is not None and a.id not in b.supersedes:
                found.append(
                    (
                        (_key(b.id), 1, _key(a.id)),
                        Finding(
                            "asymmetric-supersession",
                            "error",
                            b.id,
                            f"{a.id} is superseded_by {b.id}, but {b.id} supersedes does not list {a.id}",
                            b.origin,
                        ),
                    )
                )
    return [f for _, f in sorted(found, key=lambda pair: pair[0])]


def check_status_consistency(corpus: Corpus) -> list[Finding]:
    """`superseded_by` is non-empty iff `status` is `superseded`. Sorted by record key."""
    findings: list[Finding] = []
    for record in corpus.records.values():
        if record.superseded_by and record.status is not Status.SUPERSEDED:
            message = (
                f"{record.id} has superseded_by but status is {record.status.value}, not superseded"
            )
        elif record.status is Status.SUPERSEDED and not record.superseded_by:
            message = f"{record.id} is superseded but superseded_by is empty"
        else:
            continue
        findings.append(Finding("status-inconsistent", "error", record.id, message, record.origin))
    return sorted(findings, key=lambda f: _key(f.subject) if f.subject else "")


def _find_cycles(corpus: Corpus) -> list[tuple[str, ...]]:
    """Every distinct cycle over `supersedes`, as keys rotated to start at the smallest.

    Depth-first with white/grey/black colouring: a node is expanded once, so the walk
    terminates on any graph including cycles; an edge to a grey node closes a cycle.
    """
    white, grey, black = 0, 1, 2
    colour: dict[str, int] = {key: white for key in corpus.records}
    cycles: set[tuple[str, ...]] = set()

    for root in corpus.records:
        if colour[root] != white:
            continue
        path: list[str] = [root]
        colour[root] = grey
        stack = [iter(_successors(corpus, root))]
        while stack:
            nxt = next(stack[-1], None)
            if nxt is None:
                colour[path.pop()] = black
                stack.pop()
            elif colour[nxt] == grey:
                members = path[path.index(nxt) :]
                start = members.index(min(members))
                cycles.add(tuple(members[start:] + members[:start]))
            elif colour[nxt] == white:
                colour[nxt] = grey
                path.append(nxt)
                stack.append(iter(_successors(corpus, nxt)))
    return sorted(cycles)


def _successors(corpus: Corpus, key: str) -> list[str]:
    return sorted(str(g) for g in corpus.records[key].supersedes if corpus.get(g) is not None)


def check_no_supersession_cycles(corpus: Corpus) -> list[Finding]:
    """A record must not (transitively) supersede itself.

    Walks `supersedes`, the authoritative direction. A cycle present only in
    `superseded_by` surfaces as `asymmetric-supersession` (the missing mirrors are the
    primary defect); once that is fixed the cycle becomes visible here.

    One finding per distinct cycle, subject the smallest member, message naming all
    members. Sorted by cycle (its keys, starting at the smallest).
    """
    findings: list[Finding] = []
    for cycle in _find_cycles(corpus):
        subject = corpus.records[cycle[0]]
        members = " -> ".join(cycle)
        findings.append(
            Finding(
                "supersession-cycle",
                "error",
                subject.id,
                f"supersession cycle: {members} -> {cycle[0]}",
                subject.origin,
            )
        )
    return findings


def _heads(corpus: Corpus, target: DecisionRecord) -> tuple[GlobalId, ...] | None:
    """The current heads of `target`'s supersession chain, sorted; `None` on a cycle.

    A head is a record reachable through `superseded_by` whose own `superseded_by` is
    empty. Ids absent from the corpus are skipped. A cycle in the `superseded_by` chain
    yields `None` (the walk is independently cycle-guarded, so it always terminates) and
    callers emit nothing; the cycle itself is reported by `check_no_supersession_cycles`
    when it is mirrored in `supersedes`, otherwise as `asymmetric-supersession`.
    """
    heads: dict[str, GlobalId] = {}
    done: set[str] = set()
    on_path: set[str] = {_key(target.id)}

    def walk(record: DecisionRecord) -> bool:
        for gid in record.superseded_by:
            nxt = corpus.get(gid)
            key = _key(gid)
            if nxt is None or key in done:
                continue
            if key in on_path:
                return False
            if not nxt.superseded_by:
                heads[key] = gid
                done.add(key)
                continue
            on_path.add(key)
            if not walk(nxt):
                return False
            on_path.discard(key)
            done.add(key)
        return True

    if not walk(target):
        return None
    return tuple(heads[k] for k in sorted(heads))


def _stale_candidates(
    corpus: Corpus,
) -> list[tuple[DecisionRecord, Citation, DecisionRecord, tuple[GlobalId, ...]]]:
    """(citer, citation, superseded target, heads) for accepted citers, sorted by
    (citer key, target key). Targets with a cyclic or empty chain are dropped."""
    out = []
    for record in corpus.records.values():
        if record.status is not Status.ACCEPTED:
            continue
        for cite in record.cites:
            target = corpus.get(cite.target)
            if target is None or target.status is not Status.SUPERSEDED:
                continue
            heads = _heads(corpus, target)
            # None: a cyclic chain, reported as a cycle or as asymmetry. Empty: a superseded
            # record with no superseder, owned by check_status_consistency.
            if heads:
                out.append((record, cite, target, heads))
    return sorted(out, key=lambda t: (_key(t[0].id), _key(t[2].id)))


def _names(ids: tuple[GlobalId, ...]) -> str:
    return ", ".join(str(g) for g in ids)


def check_stale_citations(corpus: Corpus) -> list[Finding]:
    """An accepted record citing a superseded one must have reviewed the supersession.

    Clear iff `reviewed_against` covers *every* current head of the target's supersession
    chain (the transitive `superseded_by` closure, keeping records with empty
    `superseded_by`). A further supersession changes the head set, so an old
    acknowledgement stops covering and the finding returns. The message names the heads
    not yet covered. An acknowledgement must be able to clear what it acknowledges, so
    divergent supersession is settled by acknowledging all heads, not by a second rule.
    A cyclic or head-less chain emits nothing here (reported by the cycle, asymmetry
    and status checks instead).
    Severity `review`. Sorted by (citing record, cited target).
    """
    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for record, cite, target, heads in _stale_candidates(corpus):
        pair = (_key(record.id), _key(target.id))
        if pair in seen:  # one finding per (citer, target), however often it is cited
            continue
        uncovered = tuple(h for h in heads if h not in cite.reviewed_against)
        if not uncovered:
            continue
        seen.add(pair)
        findings.append(
            Finding(
                "stale-citation",
                "review",
                record.id,
                f"{record.id} cites {target.id}, which is superseded by "
                f"{_names(uncovered)}; review the citation and add it to "
                "reviewed_against",
                record.origin,
            )
        )
    return findings


ALL_GRAPH_CHECKS: tuple[Callable[[Corpus], list[Finding]], ...] = (
    check_supersession_symmetry,
    check_status_consistency,
    check_no_supersession_cycles,
    check_stale_citations,
)
