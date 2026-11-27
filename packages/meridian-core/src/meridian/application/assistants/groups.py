"""Coherence groups (design-review-loop §3): the blocks that must agree with each other.

Code builds the groups from the ref graph; a writing run answers each group it touches and
a review answers each group it reads. The table of spec §3 is written here by section id,
as the runner writes its per-type section tables.
"""

import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Literal

from meridian.application.docmodel import ItemGraph
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

GroupKind = Literal["component", "contract", "choice", "summary", "contract-detail", "error"]

_MENTION = re.compile(r"#[a-z0-9][a-z0-9-]*")
_META = frozenset({"id", "block_id", "authored_by"})
#: TDD sections whose entry joins a component group when it names the COMP or one of its CONs.
_NAMING = (
    "design-decisions",
    "nfr-conformance",
    "cross-cutting-concerns",
    "risks",
    "architecture-delta",
)


@dataclass(frozen=True)
class Group:
    id: str
    kind: GroupKind
    blocks: frozenset[str]


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for entry in value.values():
            yield from _texts(entry)
    elif isinstance(value, list | tuple):
        for entry in value:
            yield from _texts(entry)


def _values(item: Mapping[str, object], name: str) -> list[str]:
    value = item.get(name)
    values = [value] if isinstance(value, str) else value
    return [v for v in values if isinstance(v, str)] if isinstance(values, list | tuple) else []


def coherence_groups(
    declaration: Declaration,
    stored: StoredContent,
    ancestors: Mapping[str, StoredContent],
    graph: ItemGraph,
) -> list[Group]:
    """The groups of `stored` (`ancestors`: the full chain, the FRD included for a low-level
    TDD). A type with no row in the table has no groups."""
    del declaration  # the table names its sections; the graph already read the declaration
    if stored.document_type == "tdd":
        return _tdd_groups(stored, graph)
    if stored.document_type == "low-level-tdd":
        return _low_level_groups(stored, ancestors, graph)
    return []


def _items(stored: StoredContent, section: str) -> tuple[Mapping[str, object], ...]:
    return stored.structured.get(section, ())


def _ids(items: Sequence[Mapping[str, object]]) -> list[str]:
    return [i for item in items if isinstance(i := item.get("id"), str)]


def _blocks(items: Sequence[Mapping[str, object]]) -> set[str]:
    return {str(item["block_id"]) for item in items}


def _tdd_groups(stored: StoredContent, graph: ItemGraph) -> list[Group]:
    components, contracts = _items(stored, "components"), _items(stored, "contracts")
    flows = _blocks(_items(stored, "key-flows"))
    naming = _blocks([i for s in _NAMING for i in _items(stored, s)])
    texts = {
        str(item["block_id"]): " ".join(
            t for k, v in item.items() if k not in _META for t in _texts(v)
        )
        for items in stored.structured.values()
        for item in items
    }
    entities = {
        str(item["block_id"]): entity
        for item in _items(stored, "current-architecture")
        if isinstance(entity := item.get("entity"), str)
    }

    def users(blocks: set[str]) -> set[str]:
        """The flows that use an operation of a contract block (an op ref is an edge to it)."""
        return {f for b in blocks for f in graph.named_by.get(b, frozenset()) if f in flows}

    groups: list[Group] = []
    for comp in _ids(components):
        own = {
            str(c["block_id"]) for c in contracts if comp in _values(c, "parties")
        }  # its contracts, operations included (they live in the contract block)
        blocks = {graph.ids[comp], *own, *users(own)}
        named = {n for b in (graph.ids[comp], *own) for n in graph.named_by.get(b, frozenset())}
        blocks |= named & naming
        mentions = {m for b in blocks for m in _MENTION.findall(texts.get(b, ""))}
        blocks |= {b for b, entity in entities.items() if entity in mentions}
        groups.append(Group(comp, "component", frozenset(blocks)))
    for contract in contracts:
        if not isinstance(con := contract.get("id"), str):
            continue
        block = str(contract["block_id"])
        parties = {graph.ids[p] for p in _values(contract, "parties") if p in graph.ids}
        deltas = _blocks(
            [d for d in _items(stored, "architecture-delta") if d.get("contract") == con]
        )
        groups.append(
            Group(con, "contract", frozenset({block, *parties, *users({block}), *deltas}))
        )
    chosen = [o for o in _items(stored, "solution-options") if o.get("state") == "chosen"]
    if chosen:  # before the choice there is no chosen option to hold the design to
        choice = _blocks(
            [
                *chosen,
                *_items(stored, "design-summary"),
                *components,
                *_items(stored, "design-decisions"),
            ]
        )
        groups.append(Group("choice", "choice", frozenset(choice)))
    return groups


def _low_level_groups(
    stored: StoredContent, ancestors: Mapping[str, StoredContent], graph: ItemGraph
) -> list[Group]:
    summary = _items(stored, "design-summary")
    realized = {r for item in summary for r in _values(item, "realizes")}
    frd = ancestors["frd"]  # the caller passes the full chain
    acs = [
        a for a in frd.structured.get("acceptance-criteria", ()) if a.get("requirement") in realized
    ]
    component = {c for i in _items(stored, "parent-tdd-link") for c in _values(i, "component")}
    held = {graph.ids[i] for i in component | realized if i in graph.ids}
    dds = _blocks(_items(stored, "design-decisions"))
    groups = [Group("summary", "summary", frozenset(_blocks(summary) | held | _blocks(acs) | dds))]
    errors = _blocks(_items(stored, "error-handling"))
    details = _blocks(_items(stored, "contract-details"))
    scenarios = _items(stored, "integration-scenarios")
    scenario_blocks = _blocks(scenarios)

    def refs(field: str, item_id: str) -> set[str]:
        return _blocks([s for s in scenarios if item_id in _values(s, field)])

    for detail in _items(stored, "contract-details"):
        if not isinstance(cd := detail.get("id"), str):
            continue
        block = graph.ids[cd]
        named = {
            v.rpartition(".")[0] if "." in v else v
            for v in (*_values(detail, "contract"), *_values(detail, "operations"))
        }
        contract = {graph.ids[c] for c in named if c in graph.ids}
        near = graph.names.get(block, frozenset()) | graph.named_by.get(block, frozenset())
        by = graph.named_by.get(block, frozenset())
        blocks = {block, *contract, *refs("contracts", cd), *(near & errors)}
        blocks |= by & (dds | scenario_blocks)  # a DD or a scenario that names it in its text
        groups.append(Group(cd, "contract-detail", frozenset(blocks)))
    for error in _items(stored, "error-handling"):
        if not isinstance(eh := error.get("id"), str):
            continue
        block = graph.ids[eh]
        by = graph.named_by.get(block, frozenset()) & details
        groups.append(Group(eh, "error", frozenset({block, *refs("errors", eh), *by})))
    return groups


def groups_part(groups: Sequence[Group], graph: ItemGraph) -> str:
    """One line per group for a prompt: `- <id> (<kind>): <item ids>` (a block with no item
    id by its block id)."""
    by_block = {block: item_id for item_id, block in graph.ids.items()}
    return "\n".join(
        f"- {g.id} ({g.kind}): {', '.join(sorted(by_block.get(b, b) for b in g.blocks))}"
        for g in groups
    )


def touched(groups: Sequence[Group], changed: Collection[str]) -> list[Group]:
    """The groups that hold a block of `changed`."""
    hit = set(changed)
    return [g for g in groups if g.blocks & hit]


def decided_together(
    revisions: Sequence[tuple[int, Mapping[str, str]]], latest: StoredContent
) -> list[tuple[str, str]]:
    """The pairs of decided Design Decisions of `latest` whose block hash changed in the same
    revision (one accepted suggestion; design-review-loop §3, the decision check).
    `revisions` is (seq, block hashes) oldest first (`block_hashes`); a block is changed in a
    revision when its hash differs from the one before, or is new. A pair is in document
    order; a pending decision is in no pair."""
    decided = {
        str(i["block_id"]): str(i["id"])
        for i in latest.structured.get("design-decisions", ())
        if i.get("state") == "decided" and isinstance(i.get("id"), str)
    }
    order = {d: n for n, d in enumerate(decided.values())}
    pairs: set[tuple[str, str]] = set()
    before: Mapping[str, str] = {}
    for _, hashes in revisions:
        changed = sorted(
            (decided[b] for b, h in hashes.items() if b in decided and before.get(b) != h),
            key=order.__getitem__,
        )
        pairs.update(combinations(changed, 2))
        before = hashes
    return sorted(pairs, key=lambda p: (order[p[0]], order[p[1]]))
