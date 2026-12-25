"""A loaded document-model declaration (FR-1.16), as data.

Frozen, strict pydantic models (the fleet's house model choice, R3): unknown
keys, wrong types and bad enum values are rejected by the models themselves,
and the structural rules that span fields or objects are `model_validator`s
raising `ValueError` with the exact message the loader surfaces. The loader
(`meridian.application.docmodel.loader`) owns YAML, duplicate keys, id
injection and the translation of `ValidationError` into `DeclarationError`;
nothing here does I/O.

Validator messages are contract, not decoration: the loader prefixes them with
the dotted path, and the tests match on both.
"""

import re
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

FieldType = Literal["text", "tag", "ref", "shape", "mention", "block", "records"]
#: The types a sub-field of a `records` field may have (R2: a record holds no records).
RECORD_FIELD_TYPES: Final = ("text", "tag", "ref", "mention")
#: The form of a record's key value; a dot never appears, so `<item id>.<key>` is one name.
RECORD_KEY: Final = re.compile(r"[a-z][a-z0-9_]*")
Part = Literal["narrative", "structured"]
Role = Literal["context", "material", "input", "gate"]
Holds = Literal["list", "table", "record"]
#: "system": Meridian fills it when the document starts (the link to the parent). "code":
#: only Meridian's code fills it, from a run whose output it checked (the Research section).
PopulatedBy = Literal["agent", "system", "code"]
CreatedFrom = Literal["brief", "feature-node", "extraction", "parent"]
#: A rating's effect on ratification. "acknowledge" is retained only so v1 (frozen) still
#: parses; the acknowledgement was removed by owner ruling (2026-11-15) and the gate
#: treats it as "refuse".
RatificationEffect = Literal["refuse", "acknowledge", "none"]
#: The closed vocabulary of markdown markers the normalizer may strip.
NormalizationRule = Literal["emphasis", "strong", "strikethrough"]

#: FR-1.1's closed set of document types a lane may point at.
STREAM_TYPES: Final = ("prd", "frd", "tdd", "work-order")

#: "blueprint" was renamed "tdd" (DEC-0013). Declarations frozen before the rename still say
#: it, so each retired name is allowed up to the last version that used it.
RETIRED_STREAM_TYPES: Final = {"blueprint": 3}

_STRICT = ConfigDict(frozen=True, extra="forbid", strict=True)


class UnknownDocumentType(ValueError):
    """`Declaration.document_type` was asked for a type the declaration lacks."""


class Condition(BaseModel):
    """When a field marked `evidence: required` needs a cite (design-review-loop §6): the
    item's tag `field` holds one of `values`; or `field` is `set`; or a text field of the item,
    its records included, holds a #mention of an entity of section `mentions`; or, `field`
    alone, the parent item that the ref `field` names needs a cite by its own rule."""

    model_config = _STRICT

    field: str | None = None
    values: tuple[str, ...] = ()
    set: bool = False
    mentions: str | None = None

    @model_validator(mode="after")
    def _one_rule(self) -> "Condition":
        if (self.field is None) == (self.mentions is None) or (self.values and self.set):
            raise ValueError(
                "an evidence condition is one of {field, values}, {field, set: true}, "
                "{field} (a ref into the parent) or {mentions}"
            )
        return self

    @property
    def parent(self) -> bool:
        """The rule of the parent item that the ref `field` names."""
        return self.field is not None and not self.values and not self.set


class Field(BaseModel):
    """One field of a structured item."""

    model_config = _STRICT

    name: str
    type: FieldType
    required: bool
    many: bool = False
    values: tuple[str, ...] = ()  # tag only
    values_from: Literal["quality_areas"] | None = None  # tag only: the loader fills `values`
    # ref: "section", "ancestor_type.section" or a list of two or more of those; block: the parent type
    to: str | tuple[str, ...] | None = None
    covers: bool = False  # ref or tag: every target item or value must be named
    stem: bool = False  # ref only: the item's dotted id is numbered under this ref's target
    claims: bool = False  # ref only: a value takes a parent item
    # dotted ref only: "section.field" of this type; the ids it names, and the target items
    # that refer to them, must be named (coverage relative to that field, v15)
    covers_from: str | None = None
    # with `covers_from` only: "section.field" or "section.records.field" of this type; an id
    # that it names needs no coverage here (the document says why it is proven elsewhere)
    covers_except: str | None = None
    # records only (R2): the sub-fields of each record, and the sub-field that names a record
    fields: tuple["Field", ...] = ()
    key: str | None = None
    # the field states a fact about today: it needs an `[evidence: …]` cite (design-review-loop
    # §6), when any condition holds or none is given
    evidence: Literal["required"] | None = None
    evidence_when: tuple[Condition, ...] = ()

    @model_validator(mode="after")
    def _structural(self) -> "Field":
        if self.evidence_when and self.evidence is None:
            raise ValueError("'evidence_when' needs 'evidence: required'")
        if self.type == "records":
            self._check_records()
        elif self.fields or self.key is not None:
            raise ValueError("'key' and 'fields' are only for records")
        if self.type == "tag" and not self.values:
            raise ValueError("tag needs 'values'")
        if self.type != "tag" and self.values:
            raise ValueError("'values' is only for tags")
        if self.type in ("ref", "block") and self.to is None:
            raise ValueError(f"{self.type} needs 'to'")
        if self.type not in ("ref", "block") and self.to is not None:
            raise ValueError("'to' is only for refs and blocks")
        if self.values_from is not None and self.type != "tag":
            raise ValueError("'values_from' is only for tags")
        if self.type not in ("ref", "tag") and self.covers:
            raise ValueError("'covers' is only for refs and tags")
        if self.type != "ref" and (self.stem or self.claims):
            raise ValueError("'stem' and 'claims' are only for refs")
        if self.stem and self.many:
            raise ValueError("'stem' needs a single ref")
        if self.covers_from is not None and (
            self.type != "ref" or self.covers or any("." not in t for t in self.targets)
        ):
            raise ValueError(
                "'covers_from' is only for a ref whose targets are all dotted, not with 'covers'"
            )
        if self.covers_except is not None and self.covers_from is None:
            raise ValueError("'covers_except' needs 'covers_from'")
        if isinstance(self.to, tuple):
            if self.type != "ref":
                raise ValueError("a list 'to' is only for refs")
            if len(self.to) < 2 or any("." not in t for t in self.to):
                raise ValueError("a list 'to' has two or more dotted targets")
            if self.stem:
                raise ValueError("'stem' needs a single target")
        return self

    def _check_records(self) -> None:
        if self.key is None:
            raise ValueError("records needs 'key'")
        if self.many:
            raise ValueError("records is a list already; it takes no 'many'")
        names = [f.name for f in self.fields]
        if len(set(names)) != len(names):
            raise ValueError("records: a sub-field name is used once")
        for sub in self.fields:
            if sub.type not in RECORD_FIELD_TYPES:
                raise ValueError("a record sub-field is text, tag, ref or mention")
            if sub.covers or sub.stem or sub.claims or sub.covers_from or sub.values_from:
                raise ValueError(
                    "a record sub-field takes no 'covers', 'stem', 'claims', 'covers_from' "
                    "or 'values_from'"
                )
        key = next((f for f in self.fields if f.name == self.key), None)
        if key is None or key.type != "text" or not key.required or key.many:
            raise ValueError("records: 'key' names a required text sub-field")

    @property
    def targets(self) -> tuple[str, ...]:
        """`to` as a tuple: one entry for a string, none for no target."""
        if self.to is None:
            return ()
        return (self.to,) if isinstance(self.to, str) else self.to


class Item(BaseModel):
    """What one entry of a structured section is made of."""

    model_config = _STRICT

    id_pattern: str | None = None
    fields: tuple[Field, ...]

    @property
    def stem_field(self) -> Field | None:
        """The field the dotted id is numbered under (v6), or None."""
        return next((f for f in self.fields if f.stem), None)

    @model_validator(mode="after")
    def _stem_fields(self) -> "Item":
        stems = [field.name for field in self.fields if field.stem]
        if stems and not (self.id_pattern or "").endswith(".N"):
            raise ValueError("'stem' needs an id_pattern that ends in '.N'")
        if len(stems) > 1:
            raise ValueError("at most one field has 'stem'")
        return self

    @model_validator(mode="after")
    def _field_names(self) -> "Item":
        seen: set[str] = set()
        for field in self.fields:
            if field.name in ("id", "block_id"):
                raise ValueError(f"'{field.name}' is a reserved field name")
            if field.name in seen:
                raise ValueError(f"duplicate field '{field.name}'")
            seen.add(field.name)
        for field in self.fields:
            for condition in field.evidence_when:
                if condition.field is not None and condition.field not in seen:
                    raise ValueError(f"evidence_when names no field '{condition.field}'")
        return self


class Choice(BaseModel):
    """Which one item of a list is chosen, and what the others become (v8)."""

    model_config = _STRICT

    field: str
    chosen: str
    rejected: str
    reason: str


class Settle(BaseModel):
    """When an item of a list is settled, which fields it needs (v9)."""

    model_config = _STRICT

    field: str
    open: str
    settled: str
    needs: tuple[str, ...]


class Section(BaseModel):
    """One section of a document type (§2.1)."""

    model_config = _STRICT

    id: str
    title: str
    part: Part
    role: Role | None = None
    required: bool
    populated_by: PopulatedBy = "agent"
    guidance: str
    holds: Holds | None = None
    item: Item | None = None
    choice: Choice | None = None
    settle: Settle | None = None
    #: A save that only adds items to this section is an amendment: a ratified document
    #: stays ratified (plan-clarifications §4). A list section only.
    amendment: bool = False

    @model_validator(mode="after")
    def _structural(self) -> "Section":
        if self.part == "narrative" and (self.holds is not None or self.item is not None):
            raise ValueError("narrative section takes no 'holds' or 'item'")
        if self.amendment and self.holds != "list":
            raise ValueError("'amendment' is only for a list section")
        if self.part == "structured" and (self.holds is None or self.item is None):
            raise ValueError("structured section needs 'holds' and 'item'")
        if self.choice is not None:
            self._check_choice(self.choice)
        if self.settle is not None:
            self._check_settle(self.settle)
        return self

    def _check_settle(self, rule: Settle) -> None:
        if self.holds != "list" or self.item is None:
            raise ValueError("settle: only a list section takes a settle rule")
        fields = {f.name: f for f in self.item.fields}
        tag = fields.get(rule.field)
        if tag is None or tag.type != "tag":
            raise ValueError(f"settle.field: '{rule.field}' is not a tag field of the item")
        if tag.many or not tag.required:
            raise ValueError(f"settle.field: '{rule.field}' must be a single required tag")
        if rule.open == rule.settled:
            raise ValueError("settle: 'open' and 'settled' must differ")
        for key in ("open", "settled"):
            if getattr(rule, key) not in tag.values:
                raise ValueError(f"settle.{key}: not a value of '{rule.field}'")
        if not rule.needs:
            raise ValueError("settle.needs: name at least one field")
        for name in rule.needs:
            need = fields.get(name)
            if need is None or need.type != "text":
                raise ValueError(f"settle.needs: '{name}' is not a text field of the item")

    def _check_choice(self, choice: Choice) -> None:
        if self.holds != "list" or self.item is None:
            raise ValueError("choice: only a list section takes a choice")
        fields = {f.name: f for f in self.item.fields}
        tag = fields.get(choice.field)
        if tag is None or tag.type != "tag":
            raise ValueError(f"choice.field: '{choice.field}' is not a tag field of the item")
        if tag.many or not tag.required:
            raise ValueError(f"choice.field: '{choice.field}' must be a single required tag")
        if choice.chosen == choice.rejected:
            raise ValueError("choice: 'chosen' and 'rejected' must differ")
        for key in ("chosen", "rejected"):
            if getattr(choice, key) not in tag.values:
                raise ValueError(f"choice.{key}: not a value of '{choice.field}'")
        reason = fields.get(choice.reason)
        if reason is None or reason.type != "text":
            raise ValueError(f"choice.reason: '{choice.reason}' is not a text field of the item")


class Elsewhere(BaseModel):
    """One thing a lane excludes, and where it goes instead."""

    model_config = _STRICT

    what: str
    goes_to: str


class Lane(BaseModel):
    """What belongs in a document type, and what does not (FR-1.17)."""

    model_config = _STRICT

    belongs: tuple[str, ...]
    does_not_belong: tuple[Elsewhere, ...] = ()


class ReviewCriterion(BaseModel):
    """One question the review asks of a document type (review-fitness §1)."""

    model_config = _STRICT

    id: str
    question: str
    areas: bool = False  # the question reads the quality areas that apply to the type


class QualityArea(BaseModel):
    """One quality area, declared once; `types` names the types whose criteria read it."""

    model_config = _STRICT

    id: str
    title: str
    question: str
    types: tuple[str, ...]


class DocumentType(BaseModel):
    """One declared document type: its provenance, lane and sections."""

    model_config = _STRICT

    id: str
    title: str
    parent: str | None
    created_from: CreatedFrom
    lane: Lane
    sections: tuple[Section, ...]
    review_criteria: tuple[ReviewCriterion, ...] = ()
    # Read only by the appraisal (MERIDIAN-256): what this type decides, and who builds on it.
    owns: str | None = None
    next_writer: str | None = None

    @model_validator(mode="after")
    def _unique_section_ids(self) -> "DocumentType":
        seen: set[str] = set()
        for section in self.sections:
            if section.id in seen:
                raise ValueError(f"duplicate section id '{section.id}'")
            seen.add(section.id)
        criteria: set[str] = set()
        for criterion in self.review_criteria:
            if criterion.id in criteria:
                raise ValueError(f"duplicate criterion id '{criterion.id}'")
            criteria.add(criterion.id)
        for section in self.sections:
            for field in section.item.fields if section.item is not None else ():
                for condition in field.evidence_when:
                    if condition.mentions is not None and condition.mentions not in seen:
                        raise ValueError(
                            f"evidence_when mentions no section '{condition.mentions}'"
                        )
                    by_name = {f.name: f for f in section.item.fields}  # type: ignore[union-attr]
                    ref = by_name.get(str(condition.field))
                    if condition.parent and (
                        ref is None or ref.type != "ref" or ref.many or not ref.claims
                    ):
                        raise ValueError(
                            f"evidence_when {{field: {condition.field}}} alone needs a single"
                            " ref with 'claims' (into the parent)"
                        )
        return self

    def section(self, section_id: str) -> Section:
        for candidate in self.sections:
            if candidate.id == section_id:
                return candidate
        raise KeyError(section_id)

    def ref_target(self, to: str) -> tuple[str | None, str, str | None]:
        """(ancestor type, or None for this type; section; records field, or None) of a ref
        target. `section.records` names the records of a section of this type (an operation
        `<item id>.<key>`): a declared records field tells it from `ancestor.section` (D4);
        `ancestor.section.records` names an ancestor's records."""
        parts = to.split(".")
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]
        if len(parts) == 1:
            return None, to, None
        own = next((s for s in self.sections if s.id == parts[0]), None)
        if (
            own is not None
            and own.item is not None
            and any(f.name == parts[1] and f.type == "records" for f in own.item.fields)
        ):
            return None, parts[0], parts[1]
        return parts[0], parts[1], None


class CriterionShape(BaseModel):
    """One declared shape of an acceptance criterion (FR-1.3b)."""

    model_config = _STRICT

    id: str
    fields: tuple[str, ...]

    @model_validator(mode="after")
    def _non_empty(self) -> "CriterionShape":
        if not self.fields:
            raise ValueError("needs at least one field")
        return self


class ItemKind(BaseModel):
    """One kind of review item a drafting agent may raise (§2.4)."""

    model_config = _STRICT

    id: str
    meaning: str


class Rating(BaseModel):
    """One rating and its fixed effect on ratification (§2.4)."""

    model_config = _STRICT

    id: str
    ratification: RatificationEffect
    meaning: str


class ForcedRating(BaseModel):
    """A rule that fixes a review item's rating (§2.4)."""

    model_config = _STRICT

    kind: str
    document_type: str
    section: str
    field: str
    equals: str
    rating: str


class Normalization(BaseModel):
    """Which markdown markers authored text sheds when its identity is taken."""

    model_config = _STRICT

    strip: tuple[NormalizationRule, ...]


class Declaration(BaseModel):
    """The whole declaration: one version of the document model."""

    model_config = _STRICT

    version: int
    normalization: Normalization
    criterion_shapes: tuple[CriterionShape, ...]
    item_kinds: tuple[ItemKind, ...]
    ratings: tuple[Rating, ...]
    forced_ratings: tuple[ForcedRating, ...] = ()
    finding_classes: tuple[str, ...] = ()
    classed_kind: str | None = None
    quality_areas: tuple[QualityArea, ...] = ()
    document_types: tuple[DocumentType, ...]

    @field_validator("version", mode="before")
    @classmethod
    def _positive_integer(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("must be a positive integer")
        return value

    @model_validator(mode="after")
    def _unique_and_non_empty(self) -> "Declaration":
        for collection, what in (
            (self.document_types, "document type"),
            (self.criterion_shapes, "criterion shape"),
            (self.item_kinds, "item kind"),
            (self.ratings, "rating"),
            (self.quality_areas, "quality area"),
        ):
            seen: set[str] = set()
            for entry in collection:
                if entry.id in seen:
                    raise ValueError(f"duplicate {what} '{entry.id}'")
                seen.add(entry.id)
        # The review-item vocabulary must exist for the generators to phrase
        # (an empty enum also falls outside the vendor-strict schema subset).
        if not self.item_kinds:
            raise ValueError("item_kinds: needs at least one")
        if not self.ratings:
            raise ValueError("ratings: needs at least one")
        if self.classed_kind is not None:
            if self.classed_kind not in {kind.id for kind in self.item_kinds}:
                raise ValueError(f"classed_kind: '{self.classed_kind}' is not an item kind")
            if not self.finding_classes:
                raise ValueError("classed_kind: needs finding_classes")
        elif self.finding_classes:
            raise ValueError("finding_classes: needs classed_kind")
        for doc_type in self.document_types:
            if not doc_type.sections:
                raise ValueError(f"document_types.{doc_type.id}: needs at least one section")
        return self

    @model_validator(mode="after")
    def _cross_references(self) -> "Declaration":
        types = {t.id: t for t in self.document_types}
        for area in self.quality_areas:
            for type_id in area.types:
                if type_id not in types:
                    raise ValueError(
                        f"quality area '{area.id}': '{type_id}' is not a document type"
                    )
        for doc_type in self.document_types:
            if doc_type.parent is not None and doc_type.parent not in types:
                raise ValueError(f"unknown parent '{doc_type.parent}'")
            for elsewhere in doc_type.lane.does_not_belong:
                if not self._is_known_type(elsewhere.goes_to, types):
                    raise ValueError(f"'{elsewhere.goes_to}' is not a document type")
            for section in doc_type.sections:
                if section.item is None:
                    continue
                for field in section.item.fields:
                    for ref in (field, *field.fields):  # a records field's ref sub-fields too
                        if ref.type == "ref":
                            self._check_ref(doc_type, types, ref)
                    if field.type == "block" and field.to != doc_type.parent:
                        raise ValueError(f"'{field.to}' is not the parent of '{doc_type.id}'")
                    if field.covers_except is not None:
                        self._check_covers_except(doc_type, field.covers_except)
        self._check_forced_ratings(types)
        return self

    @staticmethod
    def _check_covers_except(doc_type: DocumentType, path: str) -> None:
        """`path` is "section.field" or "section.records.field" of `doc_type`, and names a ref."""
        section_id, _, rest = path.partition(".")
        names = rest.split(".") if rest else []
        section = next((s for s in doc_type.sections if s.id == section_id), None)
        fields = section.item.fields if section is not None and section.item is not None else ()
        found = next((f for f in fields if names and f.name == names[0]), None)
        if found is not None and len(names) == 2:
            found = next((f for f in found.fields if f.name == names[1]), None)
        if found is None or found.type != "ref" or len(names) not in (1, 2):
            raise ValueError(f"'covers_except: {path}' names no ref field of '{doc_type.id}'")

    def _is_known_type(self, name: str, types: dict[str, DocumentType]) -> bool:
        retired_until = RETIRED_STREAM_TYPES.get(name)
        if retired_until is not None and self.version <= retired_until:
            return True
        return name in STREAM_TYPES or name in types

    def _check_ref(
        self, doc_type: DocumentType, types: dict[str, DocumentType], field: Field
    ) -> None:
        assert field.to is not None  # the Field validator guarantees it
        ancestors: list[str] = []
        parent = doc_type.parent
        while parent is not None:
            ancestors.append(parent)
            parent = types[parent].parent
        for to in field.targets:
            if field.claims and not to.startswith(f"{doc_type.parent}."):
                raise ValueError("'claims' needs every target in the parent")
            ancestor_id, section_id, records = doc_type.ref_target(to)
            if ancestor_id is not None:
                if ancestor_id not in ancestors:
                    raise ValueError(f"'{ancestor_id}' is not an ancestor of '{doc_type.id}'")
                target_type = types[ancestor_id]
            else:
                target_type = doc_type
            target = next((s for s in target_type.sections if s.id == section_id), None)
            if target is None:
                raise ValueError(f"unknown section '{section_id}'")
            if target.item is None or target.item.id_pattern is None:
                raise ValueError(f"'{section_id}' has no id_pattern")
            if records is not None and not any(
                f.name == records and f.type == "records" for f in target.item.fields
            ):
                raise ValueError(f"'{section_id}' has no records field '{records}'")

    def _check_forced_ratings(self, types: dict[str, DocumentType]) -> None:
        kinds = {k.id for k in self.item_kinds}
        ratings = {r.id for r in self.ratings}
        for index, rule in enumerate(self.forced_ratings):
            where = f"forced_ratings[{index}]"
            if rule.kind not in kinds:
                raise ValueError(f"{where}: unknown kind '{rule.kind}'")
            if rule.rating not in ratings:
                raise ValueError(f"{where}: unknown rating '{rule.rating}'")
            if rule.document_type not in types:
                raise ValueError(f"{where}: unknown document type '{rule.document_type}'")
            doc_type = types[rule.document_type]
            section = next((s for s in doc_type.sections if s.id == rule.section), None)
            if section is None or section.item is None:
                raise ValueError(f"{where}: unknown structured section '{rule.section}'")
            field = next((f for f in section.item.fields if f.name == rule.field), None)
            if field is None or field.type != "tag":
                raise ValueError(f"{where}: '{rule.field}' is not a tag of {rule.section}")
            if field.many:
                raise ValueError(
                    f"{where}: '{rule.field}' is a list; a forced rating needs a single tag"
                )
            if rule.equals not in field.values:
                raise ValueError(f"{where}: '{rule.equals}' is not a value of {rule.field}")

    def document_type(self, type_id: str) -> DocumentType:
        for candidate in self.document_types:
            if candidate.id == type_id:
                return candidate
        declared = ", ".join(t.id for t in self.document_types)
        raise UnknownDocumentType(f"unknown document type '{type_id}'; declared: {declared}")
