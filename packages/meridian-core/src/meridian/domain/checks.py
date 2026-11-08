"""Supersession-graph checks and the stale-citation rules.

Whole and partial replacement are defined in binnacle ADR 0002
(docs/adr/0002-whole-and-partial-replacement.md). A bare id in `supersedes` replaces
*every* ruling of its target (target `superseded`); a `{id, part}` entry replaces *some*
(target stays `accepted`, still the authority for the rest). `superseded_by` mirrors the
whole kind only, because a non-empty `superseded_by` implies `status: superseded`;
partial replacers of a record are found by scanning the corpus.

Pure: each check takes a `Corpus` and returns findings; none raises. References to
records absent from the corpus are skipped -- `resolve_references` reports those -- so
every check is safe to run on a corpus that failed resolution.

Ordering is explicit. Each check builds its findings and sorts them by a stated key, so
the output does not depend on traversal incidentals. `ALL_GRAPH_CHECKS` fixes the order
the checks themselves run in.

Finding codes: `asymmetric-supersession`, `status-inconsistent`, `supersession-cycle`,
`stale-citation`, `partially-superseded-citation`, `mutual-partial-replacement`,
`replacement-predates-target`, `supersession-chain-too-deep`.
"""

from collections.abc import Callable

from meridian.domain.corpus import Corpus
from meridian.domain.decisions import Citation, DecisionRecord, Finding, GlobalId, Status


def _key(gid: GlobalId) -> str:
    return str(gid)


def check_supersession_symmetry(corpus: Corpus) -> list[Finding]:
    """`A.supersedes` has B iff `B.superseded_by` has A. Either side missing is a finding.

    Whole replacement only. A partial replacement (`supersedes_partial`) has no mirror by
    design -- a `superseded_by` entry would imply `status: superseded` -- so it is never
    asked for one, and a `superseded_by` that names a merely partial replacer is reported
    here as the missing whole claim.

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


def _claimants(corpus: Corpus) -> tuple[dict[str, list[GlobalId]], dict[str, list[GlobalId]]]:
    """(whole, partial): target key -> ids of the records claiming to replace it, in
    corpus (sorted) order. Callers look targets up by record key, so claims on records
    absent from the corpus are never consulted."""
    whole: dict[str, list[GlobalId]] = {}
    partial: dict[str, list[GlobalId]] = {}
    for record in corpus.records.values():
        for gid in record.supersedes:
            whole.setdefault(_key(gid), []).append(record.id)
        for claim in record.supersedes_partial:
            partial.setdefault(_key(claim.target), []).append(record.id)
    return whole, partial


def check_status_consistency(corpus: Corpus) -> list[Finding]:
    """`status` must agree with the replacement relations. Sorted by record key.

    Four invariants, all `status-inconsistent`; a record gets at most one finding, the
    first that applies:

    * `superseded_by` non-empty => `superseded`;
    * `superseded` => `superseded_by` non-empty;
    * named in any *whole* replacement claim => `superseded` (nothing in it is in force);
    * named *only* in partial claims => not `superseded` (it stays the authority for the
      rulings the partial claims did not touch).

    A record named in both kinds is `superseded`: if everything was replaced, the partial
    claims are subsumed (binnacle ADR 0002).
    """
    whole, partial = _claimants(corpus)
    findings: list[Finding] = []
    for key, record in corpus.records.items():
        superseded = record.status is Status.SUPERSEDED
        if record.superseded_by and not superseded:
            message = (
                f"{record.id} has superseded_by but status is {record.status.value}, not superseded"
            )
        elif superseded and not record.superseded_by:
            message = f"{record.id} is superseded but superseded_by is empty"
        elif key in whole and not superseded:
            message = (
                f"{record.id} is wholly replaced by {_names(tuple(whole[key]))} "
                f"but status is {record.status.value}, not superseded"
            )
        elif key in partial and key not in whole and superseded:
            message = (
                f"{record.id} is only partially replaced by {_names(tuple(partial[key]))} "
                "but status is superseded; a partial replacement leaves it in force"
            )
        else:
            continue
        findings.append(Finding("status-inconsistent", "error", record.id, message, record.origin))
    return sorted(findings, key=lambda f: _key(f.subject) if f.subject else "")


# `_heads` recurses once per link; keep well inside Python's recursion limit. Hand-authored
# chains are a handful long, so this is a guard against a runaway, not a working limit.
_MAX_CHAIN_DEPTH = 400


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
        # `>=`, not `>`: `on_path` holds the records walked *so far*, and the record this
        # frame is about to read a head through is one deeper. Stopping here means the walk
        # gives up on exactly the chains check_chain_depth reports, so the finding's claim
        # that staleness through them is not checked is true (re-review 3, nit 1).
        if len(on_path) >= _MAX_CHAIN_DEPTH:
            return False  # reported by check_chain_depth; treated like a cycle by callers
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


def _postdates(corpus: Corpus, gid: GlobalId, citer: DecisionRecord) -> bool:
    """Whether `gid` is dated strictly after `citer`.

    A replacement a citing record's author could already see is context, not news, and
    whether they read it is not this lint's job; only a replacement arriving afterwards
    makes a citation stale. Dates are the only signal available and are deliberately
    coarse: two records of the same day are treated as contemporaries, so neither is
    asked to acknowledge the other. Used by both citation checks.
    """
    other = corpus.get(gid)
    return other is not None and other.date > citer.date


def _names(ids: tuple[GlobalId, ...]) -> str:
    return ", ".join(str(g) for g in ids)


def check_stale_citations(corpus: Corpus) -> list[Finding]:
    """An accepted record citing a *wholly* superseded one must have reviewed the supersession.

    Wholly-replaced targets only (status `superseded`); partially replaced targets belong
    to `check_partially_superseded_citations`, so one target is never reported by both.

    Only heads dated strictly after the citing record count (see `_postdates`).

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
        uncovered = tuple(
            h for h in heads if h not in cite.reviewed_against and _postdates(corpus, h, record)
        )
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


def check_partially_superseded_citations(corpus: Corpus) -> list[Finding]:
    """An accepted record citing a *partially* replaced one must have reviewed it.

    Citing a partially replaced record means one of its rulings is gone and no tool can
    tell whether it was the one relied upon (binnacle ADR 0002), so this is a question
    for a human, at severity `review`: the finding does not say the citation is broken.

    The partial replacers of a target are found by scanning the corpus for
    `supersedes_partial` entries naming it (they have no `superseded_by` mirror). The
    acknowledgement must cover the *current* set of them: a replacer that has itself been
    wholly replaced is substituted by whichever records are now in force (its heads, from
    the same walk `check_stale_citations` uses), and a replacer whose chain is cyclic or
    head-less stands for itself, so the finding stays clearable. A new partial
    replacement grows the set and re-raises. The citing record is excluded from its own
    required set **wherever it appears** -- as a direct partial replacer of the target, or
    as a substituted head of one -- because a record cannot review itself; if the exclusion
    empties a replacer's requirement, that replacer counts as covered.

    Like `check_stale_citations`, only replacements dated strictly after the citing record
    are required (see `_postdates`): in portolan, 0002 must acknowledge 0004 but 0004 need
    not acknowledge 0002, though both cite and partially replace 0001. The target's own
    status is not consulted beyond `superseded`, so the check also fires for `proposed`
    and `withdrawn` targets, intentionally: a partial replacement means a ruling in them
    may be gone whatever their lifecycle state.

    A record partially replacing itself is refused at validation; a *mutual* partial pair
    (A replaces part of B and B part of A) is refused by
    `check_no_mutual_partial_replacement`, because replacement needs a ruling that was in
    force first and neither half of such a pair ever was (binnacle ADR 0002) -- so there is
    no acknowledgement to require between them. Targets with status `superseded` are
    skipped -- `check_stale_citations` owns them and
    their partial claims are subsumed. The message names each uncovered replacer with its
    part. One finding per (citer, target). Sorted by (citing record, cited target).
    """
    claims: dict[str, list[tuple[DecisionRecord, str]]] = {}
    for record in corpus.records.values():
        for claim in record.supersedes_partial:
            claims.setdefault(_key(claim.target), []).append((record, claim.part))
    findings: list[tuple[tuple[str, str], Finding]] = []
    seen: set[tuple[str, str]] = set()
    for record in corpus.records.values():
        if record.status is not Status.ACCEPTED:
            continue
        for cite in record.cites:
            target = corpus.get(cite.target)
            if target is None or target.status is Status.SUPERSEDED:
                continue
            pair = (_key(record.id), _key(target.id))
            if pair in seen:
                continue
            named: list[str] = []
            uncovered: dict[str, GlobalId] = {}
            for replacer, part in sorted(
                claims.get(_key(target.id), []), key=lambda c: (_key(c[0].id), c[1])
            ):
                if replacer.id in (record.id, target.id):
                    continue
                heads = _heads(corpus, replacer)
                required = tuple(
                    g for g in (heads or (replacer.id,)) if _postdates(corpus, g, record)
                )
                missing = [g for g in required if g not in cite.reviewed_against]
                if not missing:
                    continue
                uncovered.update((_key(g), g) for g in missing)
                now = f"; now replaced by {_names(heads)}" if heads else ""
                named.append(f"{replacer.id} ({part}{now})")
            if not named:
                continue
            seen.add(pair)
            add = _names(tuple(uncovered[k] for k in sorted(uncovered)))
            findings.append(
                (
                    pair,
                    Finding(
                        "partially-superseded-citation",
                        "review",
                        record.id,
                        f"{record.id} cites {target.id}, which is partially replaced by "
                        f"{', '.join(named)}; the replaced ruling may be the one relied on, "
                        f"so review the citation and add {add} to reviewed_against",
                        record.origin,
                    ),
                )
            )
    return [f for _, f in sorted(findings, key=lambda pair: pair[0])]


def _replaces_part_of(corpus: Corpus, replacer: str, target: str) -> bool:
    """Whether the record keyed `replacer` declares a partial replacement of `target`."""
    record = corpus.records.get(replacer)
    return record is not None and any(
        _key(claim.target) == target for claim in record.supersedes_partial
    )


def _is_mutual_partial(corpus: Corpus, a: str, b: str) -> bool:
    """Whether `a` and `b` are two *distinct* records each declaring a partial replacement
    of the other.

    Exactly that reciprocal condition on exactly that pair. Deliberately not a
    reachability walk and not "either record is half of some mutual pair elsewhere":
    `check_replacement_ordering` defers to `check_no_mutual_partial_replacement` on this
    predicate, and a guard broader than the thing it defers to deletes real findings
    (re-review 3, NEW-1). A record partially replacing *itself* never reaches here --
    `validate_front_matter` refuses it as `invalid-reference` -- and is excluded anyway.
    """
    return a != b and _replaces_part_of(corpus, a, b) and _replaces_part_of(corpus, b, a)


def _parts_of(record: DecisionRecord, target: GlobalId) -> str:
    """The parts `record` claims to replace in `target`, sorted, for a message."""
    return ", ".join(sorted(c.part for c in record.supersedes_partial if c.target == target))


def check_no_mutual_partial_replacement(corpus: Corpus) -> list[Finding]:
    """Two records must not each declare a partial replacement of the other.

    Replacement is defined over primitives (binnacle ADR 0002): it takes a ruling that
    **was in force** and a later decision taking a different position on the question that
    ruling answered. For two records that each replace part of the other, neither was ever
    in force before the other, so replacement between them is not rare -- it is
    **undefined**. Records written at the same time partition scope; they do not replace
    each other. Records written at different times admit only the later-replaces-earlier
    direction. So a mutual partial pair is an error, and **dates are irrelevant**: a shared
    `date` never made the pair coherent, it only made the field too coarse to reveal which
    record came first.

    One finding per pair, not one per direction: the defect is the pair, and neither half
    is individually at fault, so there is nothing to fix twice. The subject is the
    lexicographically smaller global id, chosen for determinism rather than blame; the
    message names both records and both parts, because the repair is to delete one of the
    two declarations and the reader has to know which two they are.

    Note what this does *not* refuse: a one-directional same-day partial replacement. A
    decision written in the morning and partly replaced by a new record that afternoon is
    real, and `date` cannot distinguish it -- see `check_replacement_ordering`. Only the
    reciprocal case is impossible.

    Sorted by (subject, other record), which is the order the walk produces.

    Finding codes: `mutual-partial-replacement`.
    """
    findings: list[Finding] = []
    for key in sorted(corpus.records):
        record = corpus.records[key]
        for other_key in sorted({_key(claim.target) for claim in record.supersedes_partial}):
            # `<=` keeps one finding per pair and makes the smaller id the subject; it also
            # drops the self-edge, which validation has already refused.
            if other_key <= key or not _is_mutual_partial(corpus, key, other_key):
                continue
            other = corpus.records[other_key]
            findings.append(
                Finding(
                    "mutual-partial-replacement",
                    "error",
                    record.id,
                    f"{record.id} replaces part of {other.id} "
                    f"({_parts_of(record, other.id)}) and {other.id} replaces part of "
                    f"{record.id} ({_parts_of(other, record.id)}); neither was in force "
                    "before the other, so neither can replace the other -- records written "
                    "together partition scope. Delete one of the two declarations",
                    record.origin,
                )
            )
    return findings


def _reaches(corpus: Corpus, start: str, goal: str) -> bool:
    """Whether `goal` is reachable from `start` along whole `supersedes` edges."""
    seen: set[str] = set()
    todo = [start]
    while todo:
        key = todo.pop()
        if key == goal:
            return True
        if key in seen or key not in corpus.records:
            continue
        seen.add(key)
        todo.extend(_successors(corpus, key))
    return False


def check_replacement_ordering(corpus: Corpus) -> list[Finding]:
    """A replacement must not be dated before the record it replaces.

    Binnacle ADR 0002 defines replacement as "a later decision" taking a different
    position, and the date rule keys the whole staleness requirement off the replacer's
    date, so one mistyped date on a replacer would silently retire every finding it should
    raise. The predicate is `replacer.date < target.date`; **same-day is allowed**, because
    two records of one day can genuinely stand in replacement order and front matter has no
    finer timestamp to order them by. A same-day typo therefore escapes: a narrow residue
    accepted over false positives on legitimate sequences. Applies to whole and partial
    replacement alike -- only the cycle exemption below is whole-only. One finding per
    (replacer, target), sorted by that pair; targets absent from the corpus are skipped
    (`resolve_references` reports them).

    Two exemptions, each because another check owns the defect and this one's remedy
    ("one of the two dates is wrong") would point at the wrong fix: a whole edge closing a
    supersession cycle, and an edge between the two halves of a *mutual partial pair*,
    where the repair is to delete a declaration rather than to correct a date.

    Finding codes: `replacement-predates-target`.
    """
    findings: list[tuple[tuple[str, str], Finding]] = []
    for record in corpus.records.values():
        # A cycle has a backwards edge under every date assignment, so no date can clear
        # it. check_no_supersession_cycles owns it; reporting it here as well would be a
        # double report with a remedy that does not exist. Exempt an edge only when that
        # check will report the cycle the edge closes, and it walks *whole* `supersedes`
        # only -- so a partial edge is never exempted, however its target reaches back.
        # Widening `_reaches` instead would exempt partial edges closing no cycle anyone
        # reports. The second exemption is the mutual partial pair, which
        # check_no_mutual_partial_replacement owns, keyed on exactly the reciprocal
        # condition for *this* edge -- a backwards edge that merely touches a record which
        # is elsewhere half of a mutual pair is still reported.
        targets = {
            _key(gid): gid
            for gid in (*record.supersedes, *(c.target for c in record.supersedes_partial))
        }
        whole = {_key(gid) for gid in record.supersedes}
        for key in sorted(targets):
            target = corpus.get(targets[key])
            if target is None or record.date >= target.date:
                continue
            if key in whole and _reaches(corpus, key, _key(record.id)):
                continue  # the replacement closes a supersession cycle
            if _is_mutual_partial(corpus, _key(record.id), key):
                continue  # owned by check_no_mutual_partial_replacement
            findings.append(
                (
                    (_key(record.id), key),
                    Finding(
                        "replacement-predates-target",
                        "error",
                        record.id,
                        f"{record.id} (dated {record.date.isoformat()}) replaces {target.id} "
                        f"(dated {target.date.isoformat()}), but a replacement cannot predate "
                        "what it replaces; one of the two dates is wrong",
                        record.origin,
                    ),
                )
            )
    return [f for _, f in sorted(findings, key=lambda pair: pair[0])]


def check_chain_depth(corpus: Corpus) -> list[Finding]:
    """A supersession chain longer than `_MAX_CHAIN_DEPTH` is reported, not walked.

    Computed iteratively over `superseded_by`. A chain running into a cycle is ignored,
    because its depth is an artefact of where the walk cut the cycle and no date or length
    can clear it. The cycle is always reported by something else -- mirrored, by
    `check_no_supersession_cycles`; unmirrored or partially mirrored, by
    `check_supersession_symmetry` -- so ignoring it here defers the depth finding rather
    than losing it: fix the cycle and a genuinely over-deep chain is reported on the next
    run. One finding for the deepest remaining chain, subject its first record, naming the
    depth. The threshold is shared with `_heads`, which stops walking exactly the chains
    reported here, so the finding's "not checked" is true *of that chain* -- a record
    citing into it from elsewhere is still checked, and may produce `stale-citation`
    alongside this finding.

    Finding codes: `supersession-chain-too-deep`.
    """
    depth: dict[str, int] = {}
    cyclic: set[str] = set()  # chains running into a cycle; owned by the cycle check
    for root in sorted(corpus.records):
        if root in depth:
            continue
        on_stack = {root}
        stack = [(root, iter(sorted(str(g) for g in corpus.records[root].superseded_by)))]
        while stack:
            key, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                on_stack.discard(key)
                reachable = [c for c in map(str, corpus.records[key].superseded_by) if c in depth]
                depth[key] = 1 + max((depth[c] for c in reachable), default=0)
                if any(c in cyclic for c in reachable):
                    cyclic.add(key)  # the taint reaches every record whose chain enters it
            elif child in on_stack:
                cyclic.add(key)  # a back edge: the depth here is an artefact of the cut
            elif child in corpus.records and child not in depth:
                on_stack.add(child)
                stack.append(
                    (child, iter(sorted(str(g) for g in corpus.records[child].superseded_by)))
                )
    walkable = {k: d for k, d in depth.items() if k not in cyclic}
    deepest = max(walkable.values(), default=0)
    if deepest <= _MAX_CHAIN_DEPTH:
        return []
    key = min(k for k, d in walkable.items() if d == deepest)
    record = corpus.records[key]
    return [
        Finding(
            "supersession-chain-too-deep",
            "error",
            record.id,
            f"supersession chain from {record.id} is {deepest} records deep, over the limit "
            f"of {_MAX_CHAIN_DEPTH}; the chain cannot be walked, so staleness through it is "
            "not checked",
            record.origin,
        )
    ]


ALL_GRAPH_CHECKS: tuple[Callable[[Corpus], list[Finding]], ...] = (
    check_supersession_symmetry,
    check_status_consistency,
    check_no_supersession_cycles,
    check_stale_citations,
    check_partially_superseded_citations,
    check_no_mutual_partial_replacement,
    check_replacement_ordering,
    check_chain_depth,
)
