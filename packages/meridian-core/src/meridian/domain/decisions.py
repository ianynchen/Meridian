"""Decision-record types and per-record front-matter validation.

The front-matter schema is the contract of the decision-lint plan
(2026-11-06-decision-pipeline-lint, "Decided here"). This module is pure: it
receives an already-parsed mapping and knows nothing of YAML or the filesystem.
Parsing is an adapter concern.

Design notes:

* **Findings, not exceptions.** `validate_front_matter` reports every problem
  it can find in one record and returns `None` for the record if there is any
  error, so one malformed record never aborts a corpus run. Exceptions are
  reserved for programmer error (the constructors below raise `ValueError`).
* **Hand-written checks, not pydantic.** Pydantic's errors are raised and
  shaped by its own taxonomy; mapping them back onto stable `Finding.code`
  values would cost more than the checks themselves, and the schema is small.
* **`Actor` mirrors `binnacle_core.domain.models.Actor`** (same `kind:id`
  string form) so ingestion needs no translation.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Literal, get_args

ActorKind = Literal["human", "agent", "engine"]
_ACTOR_KINDS: tuple[str, ...] = get_args(ActorKind)


class Status(StrEnum):
    """Lifecycle state of a decision record."""

    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


@dataclass(frozen=True)
class Actor:
    """Whoever made a decision, as `kind:id`."""

    kind: ActorKind
    id: str

    def __post_init__(self) -> None:
        if self.kind not in _ACTOR_KINDS:
            msg = f"Invalid actor kind: {self.kind}"
            raise ValueError(msg)
        if not self.id:
            msg = "Actor id must be non-empty"
            raise ValueError(msg)

    def as_str(self) -> str:
        """Return the actor as a `kind:id` string."""
        return f"{self.kind}:{self.id}"

    @classmethod
    def from_str(cls, raw: str) -> "Actor":
        """Parse `kind:id`, splitting on the first colon.

        Raises:
            ValueError: If the format or the kind is invalid.
        """
        kind, sep, actor_id = raw.partition(":")
        if not sep:
            msg = f"Invalid actor string format: {raw}"
            raise ValueError(msg)
        if kind not in _ACTOR_KINDS:
            msg = f"Invalid actor kind: {kind}"
            raise ValueError(msg)
        return cls(kind=kind, id=actor_id)  # type: ignore[arg-type]


@dataclass(frozen=True)
class GlobalId:
    """A decision id qualified by its source: `meridian:DEC-0003`."""

    source: str
    local: str

    def __str__(self) -> str:
        return f"{self.source}:{self.local}"

    @classmethod
    def parse(cls, raw: str, *, default_source: str) -> "GlobalId":
        """Parse `source:local`, or a bare `local` within `default_source`.

        Raises:
            ValueError: If either part is empty.
        """
        source, sep, local = raw.partition(":")
        if not sep:
            source, local = default_source, raw
        if not source or not local:
            msg = f"Invalid decision id: {raw!r}"
            raise ValueError(msg)
        return cls(source=source, local=local)


@dataclass(frozen=True)
class Citation:
    """A `cites` entry; `reviewed_against` is the set of ids the citation was reviewed
    against. Covering every current head of the target's supersession chain clears a
    stale-citation finding. Empty means unacknowledged."""

    target: GlobalId
    reviewed_against: tuple[GlobalId, ...]


@dataclass(frozen=True)
class PartialReplacement:
    """One `supersedes` entry that names a part: this record replaces some rulings of
    `target` and leaves the rest in force. `part` is prose for a human; nothing parses it.

    See binnacle ADR 0002 (docs/adr/0002-whole-and-partial-replacement.md). A bare id in
    `supersedes` is a *whole* replacement and a `{id, part}` mapping is a *partial* one;
    the two are distinguished by exactly one thing, whether the replacing record names
    the part.

    **`superseded_by` mirrors whole replacements only.** A partial replacement is recorded
    once, on the replacing record, with no mirror: a non-empty `superseded_by` implies
    `status: superseded`, which is exactly what partial replacement must not cause (the
    target stays `accepted`, the authority for what was not touched). To find the partial
    replacers of a record, scan the corpus for `supersedes_partial` entries naming it.
    """

    target: GlobalId
    part: str


@dataclass(frozen=True)
class DecisionRecord:
    """One validated decision record."""

    id: GlobalId
    title: str
    status: Status
    date: date
    deciders: tuple[Actor, ...]
    domain: str | None
    subjects: tuple[str, ...]
    supersedes: tuple[GlobalId, ...]
    superseded_by: tuple[GlobalId, ...]
    cites: tuple[Citation, ...]
    origin: str  # the file it came from, for findings
    supersedes_partial: tuple[PartialReplacement, ...] = ()


@dataclass(frozen=True)
class Finding:
    """A problem found by the lint. `code` is stable and kebab-case.

    `subject` is the record the finding is about; `source` is the registered source it
    concerns (the target of an unresolved reference, or a source whose count shrank).
    Orchestration compares `source`, never message text."""

    code: str
    severity: Literal["error", "review"]
    subject: GlobalId | None
    message: str
    origin: str
    source: str | None = None  # the source this finding is about, distinct from `subject`


_REQUIRED = ("id", "title", "status", "date", "deciders")
_OPTIONAL = ("domain", "subjects", "supersedes", "superseded_by", "cites")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CITE_KEYS = ("id", "reviewed_against")
_PARTIAL_KEYS = frozenset({"id", "part"})


def _finalise(
    record: DecisionRecord | None, findings: list[Finding], *, origin: str
) -> tuple[DecisionRecord | None, list[Finding]]:
    """Enforce the module's contract: a rejected record always carries at least one
    finding. Unreachable through `validate_front_matter` today -- every rejecting path
    emits its own finding -- but the invariant is load-bearing for the corpus tasks, so
    it is defended here rather than assumed."""
    if record is None and not findings:
        findings = [Finding("invalid-record", "error", None, "record could not be built", origin)]
    return record, findings


def validate_front_matter(
    raw: Mapping[str, object], *, source: str, origin: str
) -> tuple[DecisionRecord | None, list[Finding]]:
    """Validate one parsed front-matter mapping.

    Returns the record, or `None` plus at least one finding (an invariant the
    function defends structurally). Never raises on bad input.

    Null rule: for the optional list fields (`subjects`, `supersedes`,
    `superseded_by`, `cites`) a null value (a bare YAML key) means the empty
    list; for required scalars (`title`, `status`, `date`, `deciders`, `id`)
    null is a finding.

    Finding codes: `missing-field`, `unknown-field`, `invalid-field-type`,
    `invalid-id`, `invalid-status`, `invalid-date`, `invalid-decider`,
    `unknown-decider-kind`, `invalid-reference`, `invalid-record` (safety net).

    A `supersedes` entry is a bare id (whole replacement) or a mapping with exactly the
    keys `id` and `part` (partial replacement; binnacle ADR 0002). A mapping missing
    `part`, carrying other keys, or with a `part` that is not a non-blank string is one
    `invalid-reference`; so is a partial replacement of the record itself (irreflexive).
    A *mutual* partial pair (A replaces part of B and B part of A) parses here but is a
    corpus-level error, reported as `mutual-partial-replacement`: replacement means a
    *later* decision taking a different position on a ruling that **was in force**
    (binnacle ADR 0002), and neither half of such a pair was ever in force before the
    other, so replacement between them is undefined rather than merely unusual. Records
    written together partition scope; they do not replace each other. Dates do not enter
    into it -- a shared `date` only hides which record came first. It is not caught by
    `check_no_supersession_cycles`, which walks whole `supersedes` only. `superseded_by`
    takes bare ids only.
    """
    findings: list[Finding] = []
    subject: GlobalId | None = None

    def err(code: str, message: str) -> None:
        findings.append(Finding(code, "error", subject, message, origin))

    record_id: GlobalId | None = None
    raw_id = raw.get("id")
    if "id" in raw:
        if not isinstance(raw_id, str):
            err(
                "invalid-id",
                f"'id' must be a string, got {raw_id!r}: YAML parses an unquoted id such as "
                '0001 as an integer; quote it, e.g. id: "0001"',
            )
        else:
            try:
                record_id = GlobalId.parse(raw_id, default_source=source)
            except ValueError:
                err("invalid-id", f"'id' is not a valid id: {raw_id!r}")
            if record_id is not None and record_id.source != source:
                err("invalid-id", f"'id' {raw_id!r} names a different source than {source!r}")
                record_id = None
    subject = record_id

    for key in _REQUIRED:
        if key not in raw:
            err("missing-field", f"missing required field {key!r}")
    for key in raw:
        if key not in _REQUIRED and key not in _OPTIONAL:
            err("unknown-field", f"unknown field {key!r}")

    def text(key: str, *, required: bool) -> str | None:
        value = raw.get(key)
        if value is None:
            if required and key in raw:
                err("invalid-field-type", f"{key!r} must not be null")
            return None
        if not isinstance(value, str) or not value:
            err("invalid-field-type", f"{key!r} must be a non-empty string")
            return None
        return value

    def parse_id(value: object, where: str) -> GlobalId | None:
        if not isinstance(value, str):
            err("invalid-reference", f"{where} must be a string, got {value!r}")
            return None
        try:
            return GlobalId.parse(value, default_source=source)
        except ValueError:
            err("invalid-reference", f"{where} is not a valid id: {value!r}")
            return None

    def id_list(key: str) -> tuple[GlobalId, ...]:
        value = raw.get(key)
        if value is None:
            value = []
        if not isinstance(value, list):
            err("invalid-field-type", f"{key!r} must be a list")
            return ()
        parsed = [parse_id(item, f"{key!r} entry") for item in value]
        return tuple(p for p in parsed if p is not None)

    def str_list(key: str) -> tuple[str, ...]:
        value = raw.get(key)
        if value is None:
            value = []
        if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
            err("invalid-field-type", f"{key!r} must be a list of strings")
            return ()
        return tuple(str(i) for i in value)

    def supersedes_entries() -> tuple[tuple[GlobalId, ...], tuple[PartialReplacement, ...]]:
        value = raw.get("supersedes")
        if value is None:
            value = []
        if not isinstance(value, list):
            err("invalid-field-type", "'supersedes' must be a list")
            return (), ()
        whole: list[GlobalId] = []
        partial: list[PartialReplacement] = []
        for item in value:
            if not isinstance(item, Mapping):
                parsed = parse_id(item, "'supersedes' entry")
                if parsed is not None:
                    whole.append(parsed)
                continue
            part = item.get("part")
            if set(item) != _PARTIAL_KEYS:
                err(
                    "invalid-reference",
                    f"'supersedes' mapping must have exactly the keys 'id' and 'part', got {item!r}",
                )
            elif not isinstance(part, str) or not part.strip():
                err(
                    "invalid-reference",
                    f"'supersedes' part must be a non-blank string, got {part!r}",
                )
            else:
                target = parse_id(item["id"], "'supersedes' id")
                if target is not None and target == record_id:
                    err("invalid-reference", "a record cannot partially replace itself")
                elif target is not None:
                    partial.append(PartialReplacement(target, part))
        return tuple(whole), tuple(partial)

    title = text("title", required=True)
    domain = text("domain", required=False)

    status: Status | None = None
    if "status" in raw:
        try:
            status = Status(str(raw["status"]))
        except ValueError:
            allowed = ", ".join(s.value for s in Status)
            err("invalid-status", f"'status' must be one of {allowed}, got {raw['status']!r}")

    decision_date: date | None = None
    if "date" in raw:
        raw_date = raw["date"]
        if isinstance(raw_date, date) and not isinstance(raw_date, datetime):
            decision_date = raw_date
        elif isinstance(raw_date, str) and _ISO_DATE.fullmatch(raw_date):
            try:
                decision_date = date.fromisoformat(raw_date)
            except ValueError:
                pass
        if decision_date is None:
            err("invalid-date", f"'date' must be an ISO 8601 date (YYYY-MM-DD), got {raw_date!r}")

    deciders: list[Actor] = []
    if "deciders" in raw:
        raw_deciders = raw["deciders"]
        if not isinstance(raw_deciders, list) or not raw_deciders:
            err("invalid-field-type", "'deciders' must be a non-empty list")
        else:
            for item in raw_deciders:
                kind = item.partition(":")[0] if isinstance(item, str) else None
                if not isinstance(item, str) or ":" not in item or item.endswith(":"):
                    err("invalid-decider", f"decider must be 'kind:id', got {item!r}")
                elif kind not in _ACTOR_KINDS:
                    err(
                        "unknown-decider-kind",
                        f"decider kind must be one of {', '.join(_ACTOR_KINDS)}, got {kind!r}",
                    )
                else:
                    deciders.append(Actor.from_str(item))

    subjects = str_list("subjects")
    supersedes, supersedes_partial = supersedes_entries()
    superseded_by = id_list("superseded_by")

    cites: list[Citation] = []
    raw_cites = raw.get("cites")
    if raw_cites is None:
        raw_cites = []
    if not isinstance(raw_cites, list):
        err("invalid-field-type", "'cites' must be a list")
    else:
        for entry in raw_cites:
            if not isinstance(entry, Mapping):
                err("invalid-reference", f"'cites' entry must be a mapping, got {entry!r}")
                continue
            for key in entry:
                if key not in _CITE_KEYS:
                    err("unknown-field", f"unknown field {key!r} in 'cites' entry")
            if "id" not in entry:
                err("missing-field", "'cites' entry is missing 'id'")
                continue
            target = parse_id(entry["id"], "'cites' id")
            raw_reviewed = entry.get("reviewed_against")
            if raw_reviewed is None:
                raw_reviewed = []
            elif not isinstance(raw_reviewed, list):
                raw_reviewed = [raw_reviewed]  # a bare scalar is a one-element list
            reviewed = [parse_id(item, "'reviewed_against'") for item in raw_reviewed]
            if target is not None and None not in reviewed:
                cites.append(Citation(target, tuple(r for r in reviewed if r is not None)))

    if findings or record_id is None or title is None or status is None or decision_date is None:
        return _finalise(None, findings, origin=origin)
    return _finalise(
        DecisionRecord(
            id=record_id,
            title=title,
            status=status,
            date=decision_date,
            deciders=tuple(deciders),
            domain=domain,
            subjects=subjects,
            supersedes=supersedes,
            superseded_by=superseded_by,
            cites=tuple(cites),
            origin=origin,
            supersedes_partial=supersedes_partial,
        ),
        findings,
        origin=origin,
    )
