# Document-Model Declaration (DEC-0008 step 2, FR-1.16) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One YAML file declares the PRD and the FRD, and a template, the single-document
checks, an output schema and the format instructions for both are produced from it by code
that names no document type.

**Architecture:** Frozen, strict pydantic models in `meridian.domain.docmodel` describe a
loaded declaration and a document's content. `meridian.application.docmodel` holds a strict
loader (unknown keys and dangling references are errors, `ValidationError` is translated
into `DeclarationError` with a dotted path) and four pure generators, each a function of a
`Declaration`. The declaration ships as package data, one file per version. The CLI gains
one read-only command that prints what the generators produce. Task 0 first reorganises the
workspace into `packages/` (libraries) and `apps/` (runnable entry points), folding the
store and integrations distributions into `meridian-core`.

**Tech Stack:** Python ≥3.13, pydantic ≥2.9 (already a `meridian-core` dependency; the
fleet's house model choice), PyYAML through the existing `strict_yaml.load_unique`,
`importlib.resources`, `re`, pytest. No new dependency. Package `meridian-core` and app
`meridian-cli`.

**Spec:** [docs/components/document-model-declaration.md](../../components/document-model-declaration.md).
Section numbers below (§1–§6) refer to it. Executors read both documents.

## Global Constraints

- **Layering** (import-linter, `packages/meridian-core/pyproject.toml`): `adapters →
  application → domain`. `meridian.domain.docmodel` imports only the standard library and
  pydantic (pydantic is not in the "domain is pure" forbidden list, and is the fleet's
  model layer).
- **No new dependency** (GUIDELINES §7). In particular no `jsonschema`: the output schema is
  a plain `dict` and its tests assert on its structure.
- **The generators name no document type and no section** (§4). The strings `prd`, `frd`
  and every section id appear only in `v1.yaml` and in tests.
- **Checks read data, never prose** (FR-1.3a). No check inspects the wording of a text
  field; a text field is only present-and-non-blank or not.
- **A malformed declaration is an error, never a guess.** Unknown keys, dangling references
  and repeated keys raise `DeclarationError`; nothing is defaulted silently.
- **A malformed document is a finding, never an exception.** `check_document` returns
  findings for every wrong value type; it raises only for an undeclared document type.
- **Nothing here touches PostgreSQL, Tradewind or `meridian-web`** (§1).
- **Match existing patterns** (GUIDELINES §13.5): module docstrings that state the
  contract, one test per branch. The pydantic choice for `docmodel` is a reviewed decision
  (R3 below); `meridian.domain.decisions` keeps its dataclasses and is not refactored.
- Every commit passes `bash scripts/check.sh python` and `pre-commit run --all-files`.
- Branch from `main`, PR to `main`, CI green, merge. No stacked PRs. Conventional Commits.
  Commits end with `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

## Decisions taken in this plan

The spec leaves these open. Each is a default the owner can change; D1–D3 are data in
`v1.yaml`, so changing them later is an edit to that file.

| # | Question | Decision |
|---|---|---|
| D1 | What may a document's PREFIX be? | `[A-Z][A-Z0-9]{1,7}`: 2 to 8 characters, upper-case, starting with a letter. |
| D2 | Which sections are required (present and non-empty)? | PRD: Business Problem, Product Description, Personas, Goals & Success Metrics. FRD: Feature Summary, Goals Claimed, Parent PRD link, Functional Requirements, Acceptance Criteria. Every other section may be empty (FR-1.10: "a PRD may be thin"). |
| D3 | How does an AC say which REQ it belongs to? | A field `requirement` that references a Functional Requirements id, and the AC's own dotted id must share that REQ's stem (R5). |
| D4 | What does the "Parent PRD link" section hold? | Exactly one item (`holds: record`), and it is `populated_by: system` (R6). |
| D5 | Do the output schema and the checks include item ids (`GOAL-…`, `REQ-…`)? | Yes — the domain ids. Block ids are never in the schema (R2). |
| D6 | Package versions | `meridian-core` and `meridian-cli` go from 0.2.0 to 0.3.0 in Task 6. **This needs the owner's approval (GUIDELINES §11); if it is not given, skip that step.** |

## Decisions from the owner's adversarial review (2026-11-14)

Settled with the owner, one issue at a time; not to be reopened here.

| # | Decision |
|---|---|
| R1 | **Workspace reorganisation** (Task 0): `packages/` holds libraries (`meridian-core` — with the former `meridian-store` and `meridian-integrations` folded in as `meridian.adapters.store` and `meridian.adapters.integrations` — and `meridian-ui`); `apps/` holds runnable entry points (`meridian-api`, formerly `meridian-router`; `meridian-cli`; `meridian-web`). |
| R2 | **Blocks and review items are first-class** (Issue 1 + the four BlockNote seams): a narrative section is a list of narrative blocks; every block and structured item can carry a `block_id` minted by Meridian, never by the agent; a draft carries `review_items` validated by `check_document` (kinds, ratings, anchors, forced ratings); the output schema includes `review_items` and never asks for block ids. |
| R3 | **Pydantic, not a hand-rolled validator** (Issue 3): the declaration models are frozen strict pydantic models (`ConfigDict(frozen=True, extra="forbid", strict=True)`); `parse_declaration` wraps `ValidationError` into `DeclarationError` with dotted paths. |
| R4 | **Vendor-strict output schema** (Issue 2): only `object`/`array`/`string` types, `enum`, `const`, `anyOf`, `required`, `additionalProperties: false`. No `oneOf`, no `pattern`, no `minLength`/`minItems`/`maxItems` — `check_document` enforces those. A criterion is a nested object `{"shape": …, …}`, so the union wraps one field, not the whole item. Wiring `output_schema` through Tradewind's claude and langchain backends is a tracked precondition of piece 4, not of this plan. |
| R5 | **Stem matching and self-reference guards** (Issue 4): a dotted id (`AC-AB-001.2`) must share the `NNN` stem of its referenced target (`REQ-AB-001`); no reference may name its own item's id. |
| R6 | **Grouping is directional; the parent link is the system's** (Issue 5): Grouping & Sequencing items carry `goal` + `relation` + `related_goals` (+ `why`), with no duplicates in `related_goals` and the subject goal never among them; `parent-prd-link` is `populated_by: system` — rendered and checked, but excluded from the output schema and the format instructions. |

## Review Focus

1. **A field value of the wrong type** (a number, `null`, a list where text is expected, an
   item that is not a mapping): a `field-type` finding, never a crash. Task 3.
2. **A misspelt key in the declaration** (`requried: true`): `DeclarationError` naming the
   path, never a silently optional field. Task 1.
3. **A whitespace-only value in a required field**: `field-missing`. Task 3.
4. **A reference to the parent document** (an FRD's claimed goal): checked for shape only,
   and never reported as unresolved because the parent is not at hand. Task 3.
5. **A prefix carrying regex characters** (`A.B`): a `prefix-malformed` finding, and no id
   check runs against a broken pattern. Task 3.
6. **The schema stays inside the vendor subset** (R4): no `oneOf`, `pattern`, `minLength`,
   `minItems` or `maxItems` anywhere in `output_schema`'s output. Task 4 has a test that
   walks the schema and asserts it.

---

## File structure

| File | Responsibility |
|---|---|
| `packages/meridian-core/src/meridian/domain/docmodel/__init__.py` | Re-exports the names below. |
| `…/domain/docmodel/model.py` | The declaration as frozen strict pydantic models. |
| `…/domain/docmodel/content.py` | `DocumentContent`, `NarrativeBlock`, `ReviewItem`, `DocFinding`. |
| `…/domain/docmodel/ids.py` | Id patterns to regular expressions (pure stdlib). |
| `…/domain/docmodel/v1.yaml` | The declaration, version 1. |
| `packages/meridian-core/src/meridian/application/docmodel/__init__.py` | Docstring only. |
| `…/application/docmodel/loader.py` | Parse and validate; read a version from package data. |
| `…/application/docmodel/checks.py` | `check_document`, `describe_checks`. |
| `…/application/docmodel/template.py` | `empty_content`, `render_template`. |
| `…/application/docmodel/schema.py` | `output_schema`. |
| `…/application/docmodel/instructions.py` | `format_instructions`. |
| `packages/meridian-core/tests/unit/docmodel_fixtures.py` | `SYNTHETIC`, a made-up declaration shared by the tests. |
| `apps/meridian-cli/src/meridian/adapters/cli/__init__.py` | `docmodel show`. |

---

### Task 0: Workspace reorganisation (R1)

Pure moves and configuration; no behaviour change. Every move is `git mv` so history
follows.

**Files:**
- Move: `packages/meridian-store/src/meridian/adapters/store` →
  `packages/meridian-core/src/meridian/adapters/store`; its tests into
  `packages/meridian-core/tests/`; delete the emptied `packages/meridian-store`.
- Move: `packages/meridian-integrations/src/meridian/adapters/integrations` →
  `packages/meridian-core/src/meridian/adapters/integrations`; its tests likewise; delete
  the emptied `packages/meridian-integrations`.
- Move: `packages/meridian-router` → `apps/meridian-api`; rename the distribution to
  `meridian-api` and the module `meridian.adapters.router` → `meridian.adapters.api`.
- Move: `packages/meridian-cli` → `apps/meridian-cli`.
- Move: `packages/meridian-web` → `apps/meridian-web`.
- Modify: root `pyproject.toml` (workspace members), `pnpm-workspace.yaml` (add `apps/*`),
  `scripts/check.sh` (three Python sections: core, api, cli; web paths), per-package
  `pyproject.toml` files (merged dependencies and extras into `meridian-core`, including
  the `embeddings` extra), any architecture test that walks package directories, and any
  path reference in `.pre-commit-config.yaml`.
- Not modified: `.github/workflows/ci.yml` (it calls `check.sh` and workspace installs,
  which are path-agnostic; GUIDELINES §7 keeps CI config out of bounds anyway).

- [ ] **Step 1:** Move the store and integrations modules and tests into `meridian-core`;
  merge their dependencies (`psycopg[binary,pool]`-class deps from store; the optional
  `embeddings` extra from integrations) into `packages/meridian-core/pyproject.toml`.
- [ ] **Step 2:** Move router → `apps/meridian-api` (distribution `meridian-api`, module
  `meridian.adapters.api`), cli → `apps/meridian-cli`, web → `apps/meridian-web`.
- [ ] **Step 3:** Update root workspace members, `pnpm-workspace.yaml`, `scripts/check.sh`,
  and every path reference the gate finds. `uv lock` (members changed — a lockfile refresh,
  not a dependency change). `pnpm install` to refresh the pnpm lockfile's workspace layout.
- [ ] **Step 4:** Run `bash scripts/check.sh` (both toolchains) and
  `pre-commit run --all-files` — expected: green, `Contracts: 3 kept, 0 broken`, no test
  lost (compare collected-test counts before and after the move).
- [ ] **Step 5:** Commit — `refactor(workspace): packages for libraries, apps for entry points`.

---

### Task 1: The declaration's types and the strict parser

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/{__init__,model,ids}.py`
- Create: `packages/meridian-core/src/meridian/application/docmodel/{__init__,loader}.py`
- Create: `packages/meridian-core/tests/unit/docmodel_fixtures.py`
- Test: `packages/meridian-core/tests/unit/test_docmodel_loader.py`, `test_docmodel_ids.py`
- Modify: `packages/meridian-core/src/meridian/domain/__init__.py` (the docstring's
  "Scaffold: empty" paragraph becomes one sentence naming `meridian.domain.docmodel`)

**Interfaces:**
- Produces, in `meridian.domain.docmodel.model` — every class a pydantic `BaseModel` with
  `model_config = ConfigDict(frozen=True, extra="forbid", strict=True)` (R3); collections
  are tuples; YAML mappings keyed by id become tuples of models whose `id` the loader
  injects from the key:

```python
FieldType = Literal["text", "tag", "ref", "shape", "mention"]
Part = Literal["narrative", "structured"]
Role = Literal["context", "material", "input", "gate"]
Holds = Literal["list", "table", "record"]
PopulatedBy = Literal["agent", "system"]
CreatedFrom = Literal["brief", "feature-node"]
RatificationEffect = Literal["refuse", "acknowledge", "none"]
STREAM_TYPES: Final = ("prd", "frd", "blueprint", "work-order")  # FR-1.1, closed

class Field:        name: str; type: FieldType; required: bool; many: bool = False
                    values: tuple[str, ...] = ()  # tag only
                    to: str | None = None         # ref only: "section" or "type.section"
                    covers: bool = False          # ref only: every target item must be referenced
class Item:         id_pattern: str | None = None; fields: tuple[Field, ...]
class Section:      id: str; title: str; part: Part; role: Role | None = None
                    required: bool; populated_by: PopulatedBy = "agent"
                    guidance: str; holds: Holds | None = None; item: Item | None = None
class Elsewhere:    what: str; goes_to: str   # goes_to is one of STREAM_TYPES
class Lane:         belongs: tuple[str, ...]; does_not_belong: tuple[Elsewhere, ...]
class DocumentType: id: str; title: str; parent: str | None; created_from: CreatedFrom
                    lane: Lane; sections: tuple[Section, ...]
                    def section(self, section_id: str) -> Section   # KeyError if absent
class CriterionShape: id: str; fields: tuple[str, ...]
class ItemKind:     id: str; meaning: str
class Rating:       id: str; ratification: RatificationEffect; meaning: str
class ForcedRating: kind: str; document_type: str; section: str; field: str
                    equals: str; rating: str
class Declaration:  version: int; document_types: tuple[DocumentType, ...]
                    criterion_shapes: tuple[CriterionShape, ...]
                    item_kinds: tuple[ItemKind, ...]; ratings: tuple[Rating, ...]
                    forced_ratings: tuple[ForcedRating, ...] = ()
                    def document_type(self, type_id: str) -> DocumentType
                    # raises UnknownDocumentType(ValueError); message lists the declared ids

class UnknownDocumentType(ValueError): ...
```

  The structural rules are `@field_validator`/`@model_validator(mode="after")` methods
  raising `ValueError` with exactly the messages in the test table below (pydantic wraps
  them; the loader unwraps): version must be a positive integer; a narrative section takes
  no `holds`/`item`; a structured section needs `holds` and `item`; a `tag` field needs
  `values`; a shape needs at least one field; section ids are unique per type. The
  cross-object rules (a `ref`'s target exists and has an `id_pattern` where required, a
  cross-document ref names the parent, `parent` names a declared type, `goes_to` is in
  `STREAM_TYPES` or a declared type id, a forced rating's `kind`/`rating`/`document_type`/
  `section`/`field` exist and `equals` is a declared tag value) are validators on
  `Declaration`.

- Produces, in `meridian.domain.docmodel.ids` (plain module, stdlib only):

```python
PREFIX_PATTERN: Final = r"[A-Z][A-Z0-9]{1,7}"          # D1
def is_prefix(value: str) -> bool
def id_regex(pattern: str, prefix: str | None) -> re.Pattern[str]
def stem(value: str) -> str | None
# stem("AC-AB-001.2") == stem_target forms: the last run of digits before the dotted
# suffix; for an undotted id ("REQ-AB-001"), the last run of digits. None when there is
# no digit run. Used by the R5 check.
```

- Produces, in `meridian.application.docmodel.loader`:

```python
class DeclarationError(ValueError): ...   # message starts with the path, e.g.
                                          # "document_types.saga.sections[0]: unknown key 'requried'"
def parse_declaration(text: str) -> Declaration
```

  `parse_declaration` reads the text with `strict_yaml.load_unique` (duplicate keys stay
  errors), injects the mapping keys as `id` fields (`document_types`, `criterion_shapes`,
  `item_kinds`, `ratings`), calls `Declaration.model_validate`, and translates
  `ValidationError` into one `DeclarationError` for the first error: the dotted path from
  `loc` (integers rendered as `[n]`, the injected-id level rendered as the key), and the
  message — `unknown key '<k>'` for `extra_forbidden`, `missing key '<k>'` for `missing`,
  the validator's own `ValueError` text stripped of pydantic's `Value error, ` prefix
  otherwise. `yaml.YAMLError` is re-raised as `DeclarationError`.

- [ ] **Step 1: Write `docmodel_fixtures.py`.** `SYNTHETIC: str` is this YAML. It uses names
  that exist nowhere else, which is what later tasks rely on to prove the generators are
  generic.

```yaml
version: 7
criterion_shapes:
  ritual: [omen, rite]
  tally: [count]
item_kinds:
  hunch: "the agent proposed this"
ratings:
  halt: {ratification: refuse, meaning: "stops ratification"}
  nod: {ratification: acknowledge, meaning: "needs one acknowledgement"}
  note: {ratification: none, meaning: "no effect"}
forced_ratings:
  - {kind: hunch, document_type: saga, section: riddles, field: weight, equals: HEAVY, rating: halt}
document_types:
  saga:
    title: Saga
    parent: null
    created_from: brief
    lane:
      belongs: ["the tale"]
      does_not_belong:
        - {what: "the telling", goes_to: frd}
    sections:
      - {id: preface, title: Preface, part: narrative, role: context, required: true, guidance: "Why the tale is told."}
      - id: heroes
        title: Heroes
        part: structured
        role: material
        required: true
        guidance: "Who acts."
        holds: list
        item:
          id_pattern: "HERO-{prefix}-NNN"
          fields:
            - {name: name, type: text, required: true}
            - {name: epithets, type: text, required: false, many: true}
      - id: deeds
        title: Deeds
        part: structured
        required: false
        guidance: "What was done, and how it is known."
        holds: list
        item:
          id_pattern: "DEED-{prefix}-NNN.N"
          fields:
            - {name: hero, type: ref, to: heroes, required: true, covers: true}
            - {name: proof, type: shape, required: true}
      - id: fellowships
        title: Fellowships
        part: structured
        required: false
        guidance: "Who leads whom."
        holds: list
        item:
          fields:
            - {name: leader, type: ref, to: heroes, required: true}
            - {name: members, type: ref, to: heroes, required: true, many: true}
      - id: riddles
        title: Riddles
        part: structured
        role: gate
        required: false
        guidance: "What is not known."
        holds: table
        item:
          fields:
            - {name: riddle, type: text, required: true}
            - {name: weight, type: tag, values: [HEAVY, LIGHT], required: true}
  ballad:
    title: Ballad
    parent: saga
    created_from: feature-node
    lane: {belongs: ["one deed"], does_not_belong: []}
    sections:
      - id: origin
        title: Origin
        part: structured
        required: true
        populated_by: system
        guidance: "The saga it comes from."
        holds: record
        item:
          fields:
            - {name: hero, type: ref, to: saga.heroes, required: true}
            - {name: place, type: mention, required: false}
      - id: verses
        title: Verses
        part: structured
        required: true
        guidance: "What is sung."
        holds: list
        item:
          id_pattern: "VERSE-{prefix}-NNN"
          fields:
            - {name: line, type: text, required: true}
```

  (`fellowships` exercises R6's duplicate/overlap checks; `origin` is the system-populated
  record section, so `ballad` keeps `verses` as an agent-authored required section.)

- [ ] **Step 2: Write the failing tests** in `test_docmodel_ids.py`:

```python
def test_id_regex_with_a_prefix():
    r = id_regex("HERO-{prefix}-NNN", "AB")
    assert r.fullmatch("HERO-AB-001") and not r.fullmatch("HERO-AB-01") and not r.fullmatch("HERO-XY-001")

def test_id_regex_dotted_suffix_is_one_or_more_digits():
    r = id_regex("DEED-{prefix}-NNN.N", "AB")
    assert r.fullmatch("DEED-AB-001.2") and r.fullmatch("DEED-AB-001.12") and not r.fullmatch("DEED-AB-001")

def test_a_letter_n_in_the_name_is_literal():
    r = id_regex("NFR-{prefix}-NNN", "AB")
    assert r.fullmatch("NFR-AB-007") and not r.fullmatch("1FR-AB-007")

def test_id_regex_without_a_prefix_accepts_any_valid_prefix():
    assert id_regex("HERO-{prefix}-NNN", None).fullmatch("HERO-XY9-123")

def test_stem():
    assert stem("AC-AB-001.2") == "001" and stem("REQ-AB-001") == "001"
    assert stem("DEED-AB-032.12") == "032" and stem("none") is None

@pytest.mark.parametrize("value", ["A", "ab", "9A", "A.B", "ABCDEFGHI", ""])
def test_is_prefix_rejects(value): assert not is_prefix(value)
```

  and in `test_docmodel_loader.py`, one test per rule. Each mutates `SYNTHETIC` by string
  replacement and asserts `pytest.raises(DeclarationError, match=…)` on the path:

  | Test | Mutation | `match` |
  |---|---|---|
  | `test_parses_the_synthetic_declaration` | none | asserts `version == 7`, type ids `("saga", "ballad")`, `document_type("saga").section("deeds").item.fields[0].covers is True`, `fields[1].type == "shape"`, `section("origin").populated_by == "system"`, shapes `("ritual", "tally")` in file order |
  | `test_unknown_key_is_an_error` | `required: true, guidance: "Why` → `requried: true, guidance: "Why` | `sections\[0\]: unknown key 'requried'` |
  | `test_repeated_key_is_an_error` | append a second `version: 8` line | `duplicate key` |
  | `test_missing_key_is_an_error` | drop `title: Saga` | `document_types.saga: missing key 'title'` |
  | `test_duplicate_section_id` | rename `riddles` to `heroes` | `duplicate section id 'heroes'` |
  | `test_narrative_section_with_an_item` | add `holds: list` to `preface` | `narrative section takes no 'holds'` |
  | `test_structured_section_without_an_item` | drop the `riddles` item | `structured section needs 'holds' and 'item'` |
  | `test_tag_without_values` | `values: [HEAVY, LIGHT], ` removed | `tag needs 'values'` |
  | `test_ref_to_unknown_section` | `to: heroes` → `to: villains` (the `deeds` one) | `unknown section 'villains'` |
  | `test_ref_to_a_section_without_ids` | `to: heroes` → `to: riddles` (the `deeds` one) | `'riddles' has no id_pattern` |
  | `test_cross_document_ref_must_name_the_parent` | `to: saga.heroes` → `to: ballad.origin` | `'ballad' is not the parent` |
  | `test_unknown_parent` | `parent: saga` → `parent: epic` | `unknown parent 'epic'` |
  | `test_goes_to_outside_the_closed_set` | `goes_to: frd` → `goes_to: memo` | `'memo' is not a document type` |
  | `test_forced_rating_names_must_exist` | `rating: halt` → `rating: stop` | `forced_ratings\[0\]: unknown rating 'stop'` |
  | `test_forced_rating_value_must_be_a_declared_tag` | `equals: HEAVY` → `equals: HUGE` | `'HUGE' is not a value of weight` |
  | `test_empty_shape` | `tally: [count]` → `tally: []` | `criterion_shapes.tally: needs at least one field` |
  | `test_version_must_be_a_positive_integer` | `version: 7` → `version: "7"` | `version: must be a positive integer` |
  | `test_not_a_mapping` | text `- a\n- b` | `declaration: must be a mapping` |
  | `test_unknown_document_type_lists_the_declared_ones` | call `.document_type("epic")` | `UnknownDocumentType`, message contains `saga, ballad` |
  | `test_models_are_frozen` | assign to a parsed section's `title` | `pydantic.ValidationError` (frozen) |

- [ ] **Step 3: Run them.** `uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests/unit/test_docmodel_loader.py packages/meridian-core/tests/unit/test_docmodel_ids.py -q` — expected: collection error, `No module named 'meridian.domain.docmodel'`.

- [ ] **Step 4: Implement `model.py` and `ids.py`.** `id_regex` is this algorithm:

```python
def id_regex(pattern: str, prefix: str | None) -> re.Pattern[str]:
    out = []
    # A run of N is a digit run only when no letter touches it, so the N of "NFR" stays literal.
    for part in re.split(r"(\{prefix\}|\.N$|(?<![A-Za-z])N+(?![A-Za-z]))", pattern):
        if part == "{prefix}":
            out.append(re.escape(prefix) if prefix is not None else PREFIX_PATTERN)
        elif part == ".N":
            out.append(r"\.\d+")
        elif part and set(part) == {"N"}:
            out.append(rf"\d{{{len(part)}}}")
        else:
            out.append(re.escape(part))
    return re.compile("".join(out))
```

  `stem(value)`: the last `\d+` run in the id with any dotted suffix (`\.\d+$`) removed
  first; `None` when no digit run remains.

- [ ] **Step 5: Implement `parse_declaration`** as specified in Interfaces. Defaults, and
  only these (declared on the models): `many: false`, `covers: false`, `role: null`,
  `populated_by: agent`, `forced_ratings: []`, `parent: null`. Order of types, sections,
  fields, shapes, kinds and ratings is file order.

- [ ] **Step 6: Run the tests** — expected: all pass. Then
  `bash scripts/check.sh python` — expected: green, `Contracts: 3 kept, 0 broken`.

- [ ] **Step 7: Commit** — `feat(core): document-model declaration types and strict parser`.

---

### Task 2: Version 1 of the declaration, and loading by version

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v1.yaml`
- Modify: `packages/meridian-core/src/meridian/application/docmodel/loader.py`
- Test: `packages/meridian-core/tests/unit/test_docmodel_v1.py`

**Interfaces:**
- Consumes: `parse_declaration`, `DeclarationError` (Task 1).
- Produces:

```python
def available_versions() -> tuple[int, ...]            # ascending; from v<N>.yaml beside the model
def load_declaration(version: int | None = None) -> Declaration
# None means the highest. An absent version raises DeclarationError("version 9: not found; available: 1").
# A file whose `version` differs from its name raises DeclarationError("v1.yaml: declares version 2").
```

- [ ] **Step 1: Write the failing tests** in `test_docmodel_v1.py`:

```python
REQUIREMENTS = Path(__file__).parents[4] / "docs" / "REQUIREMENTS.md"

def table_titles(marker: str) -> list[str]:
    """First column of the first table after the line containing `marker`."""

def test_latest_is_version_one():
    assert available_versions() == (1,) and load_declaration().version == 1

def test_prd_sections_match_fr_1_10():
    assert [s.title for s in load_declaration().document_type("prd").sections] == table_titles("**FR-1.10 PRD template.**")

def test_frd_sections_match_fr_1_11():
    assert [s.title for s in load_declaration().document_type("frd").sections] == table_titles("**FR-1.11 FRD template.**")

def test_required_sections():          # D2
    d = load_declaration()
    assert [s.id for s in d.document_type("prd").sections if s.required] == ["business-problem", "product-description", "personas", "goals"]
    assert [s.id for s in d.document_type("frd").sections if s.required] == ["feature-summary", "goals-claimed", "parent-prd-link", "functional-requirements", "acceptance-criteria"]

def test_only_the_parent_link_is_system_populated():   # R6
    d = load_declaration()
    assert [s.id for t in d.document_types for s in t.sections if s.populated_by == "system"] == ["parent-prd-link"]

def test_grouping_is_directional():                    # R6
    fields = {f.name: f for f in load_declaration().document_type("prd").section("grouping-sequencing").item.fields}
    assert fields["goal"].type == "ref" and not fields["goal"].many
    assert fields["related_goals"].type == "ref" and fields["related_goals"].many

def test_shapes_ratings_and_kinds():
    d = load_declaration()
    assert {s.id: s.fields for s in d.criterion_shapes} == {"behavioural": ("given", "when", "then"), "threshold": ("metric", "operator", "value", "conditions"), "invariant": ("always",)}
    assert [(r.id, r.ratification) for r in d.ratings] == [("blocking", "refuse"), ("major", "acknowledge"), ("advisory", "none")]
    assert [k.id for k in d.item_kinds] == ["recommendation", "question", "assumption", "confirmation"]

def test_an_arch_determining_question_is_forced_blocking():
    assert {(f.document_type, f.kind, f.equals, f.rating) for f in load_declaration().forced_ratings} == {("prd", "question", "ARCH-DETERMINING", "blocking"), ("frd", "question", "ARCH-DETERMINING", "blocking")}

def test_every_ac_belongs_to_a_requirement_and_every_requirement_is_covered():   # D3
    field = next(f for f in load_declaration().document_type("frd").section("acceptance-criteria").item.fields if f.name == "requirement")
    assert (field.type, field.to, field.covers, field.required) == ("ref", "functional-requirements", True, True)

def test_an_absent_version_is_an_error():
    with pytest.raises(DeclarationError, match="version 9: not found; available: 1"): load_declaration(9)
```

- [ ] **Step 2: Run them** — expected: fail, `cannot import name 'load_declaration'`.

- [ ] **Step 3: Write `v1.yaml`.** The content is fixed here. Guidance text restates FR-1.10
  and FR-1.11's "What goes in it" column in one or two plain sentences each.

```yaml
version: 1

criterion_shapes:
  behavioural: [given, when, then]
  threshold: [metric, operator, value, conditions]
  invariant: [always]

item_kinds:
  recommendation: "The agent proposed this content; the operator's input did not state it."
  question: "The agent could not know this and wrote an entry in Open Questions."
  assumption: "The agent took this to be true and wrote an entry in Constraints & Assumptions."
  confirmation: "An assumption the agent is less sure of; it asks the operator to confirm it."

ratings:
  blocking: {ratification: refuse, meaning: "A wrong answer changes the product's shape. Ratification is refused while the item is open."}
  major: {ratification: acknowledge, meaning: "It matters, but the document is usable either way. Ratification needs one acknowledgement of all open major items."}
  advisory: {ratification: none, meaning: "Worth knowing. No effect on ratification."}

forced_ratings:
  - {kind: question, document_type: prd, section: open-questions, field: class, equals: ARCH-DETERMINING, rating: blocking}
  - {kind: question, document_type: frd, section: open-questions, field: class, equals: ARCH-DETERMINING, rating: blocking}

document_types:
  prd:
    title: Product Requirements Document
    parent: null
    created_from: brief
    lane:
      belongs:
        - "the problem and who has it"
        - "the outcomes wanted and how success is measured"
        - "the limits: non-goals, constraints, product-wide quality targets"
      does_not_belong:
        - {what: "individual requirements and acceptance criteria", goes_to: frd}
        - {what: "how the product is built: components, technology, data design", goes_to: blueprint}
    sections:
      - {id: business-problem, title: Business Problem, part: narrative, role: context, required: true,
         guidance: "Why this product exists, and what it costs not to build it."}
      - {id: current-state, title: Current State, part: narrative, role: context, required: false,
         guidance: "What exists today, cited from known facts about the current system. Leave empty when nothing is known."}
      - {id: product-description, title: Product Description, part: narrative, role: context, required: true,
         guidance: "What the thing is and how someone encounters it. Three to five sentences."}
      - id: personas
        title: Personas
        part: structured
        role: material
        required: true
        guidance: "The named roles that use the product. Few."
        holds: list
        item:
          fields:
            - {name: name, type: text, required: true}
            - {name: description, type: text, required: true}
      - id: goals
        title: Goals & Success Metrics
        part: structured
        role: material
        required: true
        guidance: "Outcomes, not features. Each goal carries a measurable condition that shows it was met."
        holds: list
        item:
          id_pattern: "GOAL-{prefix}-NNN"
          fields:
            - {name: outcome, type: text, required: true}
            - {name: success_metric, type: text, required: true}
      - id: non-goals
        title: Non-Goals
        part: structured
        role: material
        required: false
        guidance: "What the product will not do. NEVER means it is ruled out; NOT-YET means leave room for it. One line of why."
        holds: list
        item:
          fields:
            - {name: statement, type: text, required: true}
            - {name: tag, type: tag, values: [NEVER, NOT-YET], required: true}
            - {name: why, type: text, required: true}
      - id: nfrs
        title: Product-wide NFRs
        part: structured
        role: input
        required: false
        guidance: "Quality targets that hold for the whole product. Each states a measurable target."
        holds: list
        item:
          id_pattern: "NFR-{prefix}-NNN"
          fields:
            - {name: statement, type: text, required: true}
            - {name: target, type: text, required: true}
      - id: constraints-assumptions
        title: Constraints & Assumptions
        part: structured
        role: material
        required: false
        guidance: "A constraint is a fact imposed on the product. An assumption is something taken to be true that would invalidate features if false."
        holds: list
        item:
          fields:
            - {name: kind, type: tag, values: [constraint, assumption], required: true}
            - {name: statement, type: text, required: true}
      - id: grouping-sequencing
        title: Grouping & Sequencing
        part: structured
        role: material
        required: false
        guidance: "Which goals must ship together, and which are meaningless before others. Each entry names one subject goal, the relation, and the goals it relates to."
        holds: list
        item:
          fields:
            - {name: goal, type: ref, to: goals, required: true}
            - {name: relation, type: tag, values: [ships-with, requires], required: true}
            - {name: related_goals, type: ref, to: goals, required: true, many: true}
            - {name: why, type: text, required: true}
      - id: terminology
        title: Terminology
        part: structured
        role: material
        required: false
        guidance: "One name per concept, and the near-synonyms that are deliberately not the same thing."
        holds: table
        item:
          fields:
            - {name: term, type: text, required: true}
            - {name: definition, type: text, required: true}
            - {name: not_the_same_as, type: text, required: false, many: true}
      - id: open-questions
        title: Open Questions
        part: structured
        role: gate
        required: false
        guidance: "What is not yet known. ARCH-DETERMINING: a product question whose answer shapes the architecture. DEFERRABLE: can be answered later."
        holds: list
        item:
          fields:
            - {name: question, type: text, required: true}
            - {name: class, type: tag, values: [ARCH-DETERMINING, DEFERRABLE], required: true}

  frd:
    title: Feature Requirements Document
    parent: prd
    created_from: feature-node
    lane:
      belongs:
        - "one feature's behaviours"
        - "how each behaviour is verified"
      does_not_belong:
        - {what: "product-wide context, goals and vocabulary", goes_to: prd}
        - {what: "how the feature is built: components, technology, data design", goes_to: blueprint}
    sections:
      - {id: feature-summary, title: Feature Summary, part: narrative, required: true,
         guidance: "What this capability is. It must have its own acceptance criteria and its own blueprint."}
      - id: goals-claimed
        title: Goals Claimed
        part: structured
        required: true
        guidance: "The PRD goals this feature delivers, by id."
        holds: list
        item:
          fields:
            - {name: goal, type: ref, to: prd.goals, required: true}
      - id: parent-prd-link
        title: Parent PRD link
        part: structured
        required: true
        populated_by: system
        guidance: "The PRD, and the feature node this FRD was created from. Filled in by Meridian."
        holds: record
        item:
          fields:
            - {name: prd, type: text, required: true}
            - {name: feature_node, type: text, required: true}
      - {id: user-stories, title: User Stories, part: narrative, required: false,
         guidance: "Few. Each names a role, an outcome, and the reason."}
      - id: functional-requirements
        title: Functional Requirements
        part: structured
        required: true
        guidance: "One behaviour each."
        holds: list
        item:
          id_pattern: "REQ-{prefix}-NNN"
          fields:
            - {name: statement, type: text, required: true}
      - id: acceptance-criteria
        title: Acceptance Criteria
        part: structured
        required: true
        guidance: "Each belongs to one requirement, shares its number, and has one shape: behavioural, threshold or invariant."
        holds: list
        item:
          id_pattern: "AC-{prefix}-NNN.N"
          fields:
            - {name: requirement, type: ref, to: functional-requirements, required: true, covers: true}
            - {name: criterion, type: shape, required: true}
      - id: feature-nfrs
        title: Feature-specific NFRs
        part: structured
        required: false
        guidance: "Only targets specific to this feature, or tightenings of a PRD NFR, which is named by id and not restated."
        holds: list
        item:
          id_pattern: "NFR-{prefix}-NNN"
          fields:
            - {name: statement, type: text, required: true}
            - {name: target, type: text, required: true}
            - {name: tightens, type: ref, to: prd.nfrs, required: false}
      - id: dependencies
        title: Dependencies & Affected Components
        part: structured
        required: false
        guidance: "The components this feature depends on or changes, each as a #mention."
        holds: list
        item:
          fields:
            - {name: mention, type: mention, required: true}
      - id: out-of-scope
        title: Out of Scope
        part: structured
        required: false
        guidance: "What this feature deliberately leaves to a sibling FRD, which is named."
        holds: list
        item:
          fields:
            - {name: statement, type: text, required: true}
            - {name: sibling, type: text, required: true}
      - id: open-questions
        title: Open Questions
        part: structured
        role: gate
        required: false
        guidance: "What is not yet known, classed as in the PRD."
        holds: list
        item:
          fields:
            - {name: question, type: text, required: true}
            - {name: class, type: tag, values: [ARCH-DETERMINING, DEFERRABLE], required: true}
```

- [ ] **Step 4: Implement `available_versions` and `load_declaration`** with
  `importlib.resources.files("meridian.domain.docmodel")`, matching `v(\d+)\.yaml`.

- [ ] **Step 5: Confirm the file ships in the wheel.**
  Run: `uv build --package meridian-core -o /tmp/mc-wheel && unzip -l /tmp/mc-wheel/*.whl | grep v1.yaml`
  Expected: one line ending `meridian/domain/docmodel/v1.yaml`. If it is absent, stop and
  report: the fix is a build-configuration change, which needs the owner (GUIDELINES §7).

- [ ] **Step 6: Run the tests and the gate** — expected: pass, gate green.

- [ ] **Step 7: Commit** — `feat(core): document-model declaration v1 for PRD and FRD`.

---

### Task 3: The content model and the checks

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/content.py`
- Create: `packages/meridian-core/src/meridian/application/docmodel/checks.py`
- Test: `packages/meridian-core/tests/unit/test_docmodel_checks.py`

**Interfaces:**
- Consumes: `Declaration`, `id_regex`, `is_prefix`, `stem`, `parse_declaration`, `SYNTHETIC`.
- Produces, in `meridian.domain.docmodel.content` (frozen strict pydantic, as in Task 1 —
  except `structured`'s item mappings, whose values are deliberately `object`: a malformed
  item is the checks' business, not a parse error):

```python
class NarrativeBlock(BaseModel):            # R2: a narrative section is blocks, not a string
    block_id: str | None = None             # minted by Meridian when stored; never by the agent
    markdown: str

class ReviewItem(BaseModel):                # R2: part of the draft's validated output
    kind: str
    rating: str
    section: str
    item: str | None = None                 # a domain id, "#<index from 1>", or None
    note: str

class DocumentContent(BaseModel):
    document_type: str
    prefix: str
    narrative: Mapping[str, tuple[NarrativeBlock, ...]]       # section id -> blocks
    structured: Mapping[str, tuple[Mapping[str, object], ...]]  # section id -> items
    review_items: tuple[ReviewItem, ...] = ()

class DocFinding(BaseModel):
    code: str                 # stable, kebab-case; the table below is the full set
    section: str | None       # section id; None for a document-level finding
    item: str | None          # the item's id when it has a well-formed one, else "#<index from 1>"
    field: str | None
    message: str
```

- Produces, in `meridian.application.docmodel.checks`:

```python
def check_document(declaration: Declaration, content: DocumentContent) -> list[DocFinding]
def describe_checks(declaration: Declaration, type_id: str) -> list[str]
```

  Findings come in declaration order: document-level, then section by section, item by item,
  field by field, each section's `ref-uncovered` findings last, then the review-item
  findings. `check_document` raises `UnknownDocumentType` for an undeclared type and
  nothing else. A field value of `null` is treated exactly as the key being absent (the
  schema makes optional fields nullable, R4). An item key `block_id` is always allowed and
  never required (R2).

  | Code | Raised when |
  |---|---|
  | `prefix-malformed` | `content.prefix` fails `is_prefix`. Id and reference checks are then skipped. |
  | `section-unknown` | `narrative` or `structured` has a key that is not a declared section of that part |
  | `section-missing` | a required section is absent, has no block with non-blank markdown (narrative) or has no items (structured) |
  | `record-count` | a `record` section holds more than one item (zero reads as absent: the strict schema makes the agent emit every section, so an inapplicable optional record arrives as an empty array; a required empty one is `section-missing`) |
  | `item-malformed` | an item is not a mapping |
  | `field-unknown` | an item has a key that is not a declared field, `id` (when the item has an `id_pattern`), or `block_id` |
  | `field-missing` | a required field is absent, `null`, blank after `strip()`, or (for `many`) an empty list |
  | `field-type` | a value is not a `str` (or, for `many`, not a list of `str`; for a shape field, not a mapping) |
  | `field-newline` | a list entry or a shape value holds a newline (the portal's edit boxes are line-based; added 2026-11-30, audit fix) |
  | `tag-invalid` | a tag's value is not one of its declared values |
  | `mention-malformed` | a mention does not match `#[a-z0-9][a-z0-9-]*` |
  | `id-missing` | an item whose section declares an `id_pattern` has no `id` |
  | `id-malformed` | an `id` does not match its pattern with the document's prefix |
  | `id-duplicate` | an `id` appears twice in the document; reported on the second |
  | `ref-unresolved` | a same-document reference names no item in its target section |
  | `ref-malformed` | a parent-document reference does not match the target's id pattern with any valid prefix |
  | `ref-self` | a reference (single or `many`, same-document or parent) equals the item's own `id` (R5) |
  | `ref-stem-mismatch` | an item with a well-formed dotted id has a same-document single `ref` to an id-bearing section whose well-formed value's `stem` differs from the item's own (R5: `AC-AB-001.2` must reference `REQ-AB-001`) |
  | `ref-duplicate` | a `many` reference lists the same id twice (R6) |
  | `ref-overlap` | a `many` reference contains the value of a sibling single `ref` field with the same target section (R6: a goal cannot ship with itself) |
  | `ref-uncovered` | a `covers` reference leaves a target item unreferenced; reported on the target section and item |
  | `shape-unknown` | a shape field's mapping names no declared shape in its `shape` key |
  | `shape-field-missing` | a field of the chosen shape is absent or blank in the nested mapping |
  | `review-kind-unknown` | a review item's `kind` is not a declared item kind (R2) |
  | `review-rating-unknown` | a review item's `rating` is not a declared rating (R2) |
  | `review-anchor-unresolved` | a review item's `section` is not a declared section of this type, or its `item` names no item (by id or `#index`) in that structured section (R2) |
  | `rating-forced` | a review item matches a forced-rating rule (same kind and section, and the anchored item's field equals the rule's value) but carries a different rating (R2; §2.4) |

  A shape field's value is a **nested mapping** (R4): `{"criterion": {"shape":
  "threshold", "metric": …, "operator": …, "value": …, "conditions": …}}`. The shape's
  fields live inside it, never as siblings of the item's own fields.

  `describe_checks` returns one line per check the declaration implies for that type, in
  the same order, in the form `<section id>: <rule>`, for example
  `heroes: required section`, `heroes: every item has an id like HERO-{prefix}-NNN`,
  `heroes: name is required`, `deeds: hero names an item in heroes`,
  `deeds: hero shares the stem of the deed's own id`,
  `heroes: every item is named by a deeds.hero`, `riddles: weight is one of HEAVY, LIGHT`,
  `deeds: proof names a shape (ritual, tally) and carries that shape's fields`,
  `fellowships: members repeats no id and never names leader`, and document-level lines
  `review items: kind is one of hunch`, `review items: a hunch in riddles whose weight is
  HEAVY is rated halt`.

- [ ] **Step 1: Write the failing tests.** A helper `saga(**overrides)` returns a valid
  `DocumentContent` for the synthetic `saga` type (prefix `AB`; one `preface` block; one
  hero `HERO-AB-001`; one deed `DEED-AB-001.1` with `hero: HERO-AB-001` and
  `proof: {shape: ritual, omen: …, rite: …}`; one fellowship `{leader: HERO-AB-001,
  members: [HERO-AB-002]}` plus the second hero `HERO-AB-002` and a second deed
  `DEED-AB-002.1` covering it; one riddle rated by a matching review item) and `ballad()`
  a valid `ballad` (`origin` with `hero: HERO-XY-001`; one verse). One test per row of the
  code table, each changing one thing and asserting the exact `(code, section, item,
  field)` tuples returned. In addition:

```python
def test_a_valid_document_has_no_findings():
    assert check_document(D, saga()) == [] and check_document(D, ballad()) == []

def test_wrong_value_types_are_findings_not_crashes():        # Review Focus 1
    for bad in (7, None, ["x"], {"a": 1}):
        codes = [f.code for f in check_document(D, saga(heroes=[{"id": "HERO-AB-001", "name": bad}]))]
        assert "field-type" in codes or "field-missing" in codes
    assert [f.code for f in check_document(D, saga(heroes=["not a mapping"]))][0] == "item-malformed"

def test_whitespace_only_is_missing():                         # Review Focus 3
    assert ("field-missing", "heroes", "HERO-AB-001", "name") in tuples(check_document(D, saga(heroes=[{"id": "HERO-AB-001", "name": "  \n"}])))

def test_parent_reference_is_checked_for_shape_only():         # Review Focus 4
    assert check_document(D, ballad(hero="HERO-ZZ-999")) == []
    assert tuples(check_document(D, ballad(hero="HERO-1"))) == [("ref-malformed", "origin", "#1", "hero")]

def test_a_bad_prefix_stops_id_checks():                       # Review Focus 5
    assert [f.code for f in check_document(D, saga(prefix="A.B"))] == ["prefix-malformed"]

def test_stem_mismatch():                                      # R5
    # DEED-AB-002.1's hero changed to HERO-AB-001: stem 002 != 001
    assert ("ref-stem-mismatch", "deeds", "DEED-AB-002.1", "hero") in tuples(check_document(D, saga(deed_two_hero="HERO-AB-001")))

def test_self_and_overlap_and_duplicate_refs():                # R5, R6
    assert ("ref-overlap", "fellowships", "#1", "members") in tuples(check_document(D, saga(members=["HERO-AB-001"])))
    assert ("ref-duplicate", "fellowships", "#1", "members") in tuples(check_document(D, saga(members=["HERO-AB-002", "HERO-AB-002"])))

def test_block_id_is_always_allowed():                         # R2
    assert check_document(D, saga(hero_extra={"block_id": "b-1"})) == []

def test_review_item_checks():                                 # R2
    assert [f.code for f in check_document(D, saga(review=[ReviewItem(kind="guess", rating="halt", section="riddles", item="#1", note="?")]))] == ["review-kind-unknown"]
    assert [f.code for f in check_document(D, saga(review=[ReviewItem(kind="hunch", rating="maybe", section="riddles", item="#1", note="?")]))] == ["review-rating-unknown"]
    assert [f.code for f in check_document(D, saga(review=[ReviewItem(kind="hunch", rating="halt", section="omens", item=None, note="?")]))] == ["review-anchor-unresolved"]
    # the riddle's weight is HEAVY, so the forced rule demands halt:
    assert [f.code for f in check_document(D, saga(riddle_rating="note"))] == ["rating-forced"]

def test_unknown_type_raises():
    with pytest.raises(UnknownDocumentType): check_document(D, saga(document_type="epic"))

def test_an_added_required_field_adds_a_check_and_a_finding():  # the spec's "done" sentence
    d2 = parse_declaration(SYNTHETIC.replace("- {name: name, type: text, required: true}", "- {name: name, type: text, required: true}\n            - {name: origin, type: text, required: true}"))
    assert "heroes: origin is required" in describe_checks(d2, "saga")
    assert ("field-missing", "heroes", "HERO-AB-001", "origin") in tuples(check_document(d2, saga()))

def test_describe_checks_for_the_synthetic_type():
    assert describe_checks(D, "saga") == [ ...the full expected list, written out... ]

def test_findings_are_in_declaration_order(): ...   # two errors in riddles and one in heroes -> heroes first
```

- [ ] **Step 2: Run them** — expected: fail, `No module named 'meridian.application.docmodel.checks'`.
- [ ] **Step 3: Implement `content.py` and `checks.py`.** One private function per code
  group (sections, items and fields, ids, references, shapes, review items), composed by
  `check_document`; `describe_checks` walks the same declaration in the same order.
- [ ] **Step 4: Add `test_v1_accepts_a_minimal_prd_and_frd`** in `test_docmodel_v1.py`: a PRD
  with only its four required sections and an FRD with its five, each `== []`; and an FRD
  whose one REQ has no AC gives `("ref-uncovered", "functional-requirements", "REQ-AB-001", None)`;
  and a PRD with an ARCH-DETERMINING open question whose `question` review item is rated
  `advisory` gives `("rating-forced", …)`.
- [ ] **Step 5: Run the tests and the gate** — expected: pass, green.
- [ ] **Step 6: Commit** — `feat(core): single-document checks generated from the declaration`.

---

### Task 4: The template and the output schema

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/{template,schema}.py`
- Test: `packages/meridian-core/tests/unit/test_docmodel_template.py`, `test_docmodel_schema.py`

**Interfaces:**
- Consumes: `Declaration`, `DocumentContent`, `check_document`, `SYNTHETIC`.
- Produces:

```python
def empty_content(declaration: Declaration, type_id: str, prefix: str) -> DocumentContent
# every narrative section () and every structured section ()
def render_template(declaration: Declaration, type_id: str) -> str
def output_schema(declaration: Declaration, type_id: str) -> dict[str, object]
```

  `render_template` returns markdown, exactly this layout (shown for `saga`): a `# Saga`
  heading; then per section in order `## <title>`, a blank line, `_<guidance>_`, and for a
  structured section a further blank line and one line
  `Each item: <field>, <field> (optional), … .` with `id (HERO-{prefix}-NNN)` first when
  there is a pattern, `one of A, B` after a tag's name, and `Exactly one item.` in place of
  `Each item:` wording for a `record` (`One item: …`). A system-populated section's
  guidance line is followed by ` Filled in by Meridian.` when the guidance does not already
  say so. Sections are separated by one blank line; the text ends with one newline.

  `output_schema` returns JSON Schema (draft 2020-12) **inside the vendor-strict subset**
  (R4): every object has `additionalProperties: false` and lists **all** of its properties
  in `required`; optionality is expressed by a `["<type>", "null"]` type, never by leaving
  a property out of `required`; the only keywords used are `type`, `properties`,
  `required`, `additionalProperties`, `items`, `enum`, `const` and `anyOf`. Specifically:

  - the root object has properties `narrative`, `structured` and `review_items`;
  - `narrative` is an object with one property per **agent-populated** narrative section:
    an array of strings (the draft's paragraphs — `NarrativeBlock`s are constructed by the
    caller; the agent never sees `block_id`, R2);
  - `structured` is an object with one property per **agent-populated** structured
    section, each an array of item objects. A system-populated section is absent from the
    schema entirely (R6). An item object's properties: `id` (a string, when the item has an
    `id_pattern` — the pattern itself is checked by `check_document`, not the schema),
    every declared field — text `{"type": "string"}` (or `["string", "null"]` when
    optional), a tag `{"enum": […]}` (`anyOf` with `null` when optional), a ref a string, a
    `many` field an array of its element type (`["array", "null"]` when optional), a
    mention a string — and a shape field an `anyOf` with one object branch per declared
    shape: `{"shape": {"const": "<id>"}, <field>: {"type": "string"}, …}`, all required;
  - `review_items` is an array of objects `{kind: {"enum": [declared kinds]}, rating:
    {"enum": [declared ratings]}, section: {"enum": [this type's section ids]}, item:
    {"type": ["string", "null"]}, note: {"type": "string"}}` (R2).

- [ ] **Step 1: Write the failing tests.**

```python
def test_render_template_for_the_synthetic_type():
    assert render_template(D, "saga") == EXPECTED_SAGA_TEMPLATE      # written out in full in the test

def test_empty_content_fails_only_its_required_sections():
    assert tuples(check_document(D, empty_content(D, "saga", "AB"))) == [("section-missing", "preface", None, None), ("section-missing", "heroes", None, None)]

def test_schema_shape_for_the_synthetic_type():
    s = output_schema(D, "saga")
    assert s["required"] == ["narrative", "structured", "review_items"] and s["additionalProperties"] is False
    assert s["properties"]["narrative"]["properties"]["preface"] == {"type": "array", "items": {"type": "string"}}
    heroes = s["properties"]["structured"]["properties"]["heroes"]
    assert heroes["items"]["required"] == ["id", "name", "epithets"]
    assert heroes["items"]["properties"]["id"] == {"type": "string"}
    assert heroes["items"]["properties"]["epithets"] == {"type": ["array", "null"], "items": {"type": "string"}}
    deeds = s["properties"]["structured"]["properties"]["deeds"]["items"]
    proof = deeds["properties"]["proof"]
    assert [b["properties"]["shape"] for b in proof["anyOf"]] == [{"const": "ritual"}, {"const": "tally"}]
    assert proof["anyOf"][0]["required"] == ["shape", "omen", "rite"]
    assert s["properties"]["structured"]["properties"]["riddles"]["items"]["properties"]["weight"] == {"enum": ["HEAVY", "LIGHT"]}

def test_review_items_are_in_the_schema():                     # R2
    items = output_schema(D, "saga")["properties"]["review_items"]["items"]
    assert items["properties"]["kind"] == {"enum": ["hunch"]}
    assert items["properties"]["rating"] == {"enum": ["halt", "nod", "note"]}
    assert items["required"] == ["kind", "rating", "section", "item", "note"]

def test_system_sections_are_not_in_the_schema():              # R6
    s = output_schema(D, "ballad")
    assert "origin" not in s["properties"]["structured"]["properties"]
    assert "verses" in s["properties"]["structured"]["properties"]

def test_schema_stays_inside_the_vendor_subset():              # Review Focus 6
    forbidden = {"oneOf", "pattern", "minLength", "minItems", "maxItems"}
    def walk(node):
        if isinstance(node, dict):
            assert not (forbidden & node.keys()), node
            for v in node.values(): walk(v)
        elif isinstance(node, list):
            for v in node: walk(v)
    for t in ("saga", "ballad"): walk(output_schema(D, t))

def test_every_object_requires_all_its_properties():           # R4: strict-mode invariant
    ...  # walk: every dict with "properties" has sorted(required) == sorted(properties)

def test_schema_is_json_serialisable_and_stable():
    assert json.dumps(output_schema(D, "saga"), sort_keys=True) == json.dumps(output_schema(D, "saga"), sort_keys=True)

def test_unknown_type_raises():   # for all three functions
```

- [ ] **Step 2: Run them** — expected: fail on import.
- [ ] **Step 3: Implement both modules.**
- [ ] **Step 4: Run the tests and the gate** — expected: pass, green.
- [ ] **Step 5: Commit** — `feat(core): template and output schema generated from the declaration`.

---

### Task 5: The format instructions, and proof the generators are generic

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/instructions.py`
- Test: `packages/meridian-core/tests/unit/test_docmodel_instructions.py`,
  `packages/meridian-core/tests/architecture/test_docmodel_generators_are_generic.py`

**Interfaces:**
- Consumes: `Declaration`, `load_declaration`, `SYNTHETIC`.
- Produces: `def format_instructions(declaration: Declaration, type_id: str) -> str`

  Plain text, ending in one newline, with these blocks in this order, separated by one
  blank line. Nothing in it describes behaviour (when to recommend or ask); that is the
  assistant's own prompt (§5).

  1. `You are writing a <title>.` and, when the type has a parent,
     ` Its parent is a <parent title>.`
  2. `It covers:` then one `- ` line per `belongs`.
  3. `It does not cover:` then `- <what> (that belongs in the <goes_to title or id>)` per
     entry. Omitted when `does_not_belong` is empty.
  4. `Sections, in this order:` then per section
     `- <title> (<required|optional>, <narrative|structured>): <guidance>` and, for an
     agent-populated structured section, an indented line per field:
     `  - <name>: <text|one of A, B|the id of an item in <title>|a #mention|one of the criterion shapes>`
     with ` (optional)` and ` (one or more)` appended as they apply, and first
     `  - id: like <pattern>` when the item has one. A system-populated section's line is
     `- <title> (filled in by Meridian; do not write it)` with no field lines (R6).
  5. `Criterion shapes:` then `- <id>: <field>, <field>` per shape. Omitted when no
     agent-populated section of this type has a shape field.
  6. `Kinds of review item:` then `- <id>: <meaning>` per kind.
  7. `Ratings:` then `- <id>: <meaning>` per rating, then one line per forced rating that
     applies to this type: `A <kind> whose <field> is <equals> is always <rating>.`
  8. `Mark everything you wrote without a basis in the operator's input as a review item:
     its kind, its rating, the section and item it is about, and a short note.` (R2)

- [ ] **Step 1: Write the failing tests.**

```python
def test_instructions_for_the_synthetic_type():
    assert format_instructions(D, "saga") == EXPECTED_SAGA_INSTRUCTIONS   # written out in full

def test_child_type_names_its_parent_and_marks_system_sections():
    text = format_instructions(D, "ballad")
    assert text.startswith("You are writing a Ballad. Its parent is a Saga.")
    assert "- Origin (filled in by Meridian; do not write it)" in text
    assert "It does not cover:" not in text and "Criterion shapes:" not in text

def test_every_declared_rule_of_v1_appears():
    d = load_declaration(); text = format_instructions(d, "frd")
    for needle in ("AC-{prefix}-NNN.N", "behavioural: given, when, then", "A question whose class is ARCH-DETERMINING is always blocking.", "that belongs in the blueprint", "Parent PRD link (filled in by Meridian"):
        assert needle in text
```

  and the architecture test:

```python
def test_generators_name_no_document_type_or_section():
    d = load_declaration()
    names = {t.id for t in d.document_types} | {s.id for t in d.document_types for s in t.sections} | {s.id for s in d.criterion_shapes}
    for path in (CORE_SRC / "meridian/application/docmodel").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in names, f"{path.name} names {node.value!r}"
```

  Docstrings are string constants too, so a module docstring may not consist of exactly one
  of those names; ordinary prose is unaffected because the comparison is whole-string.

- [ ] **Step 2: Run them** — expected: fail on import; the architecture test passes vacuously
  until then, which is fine.
- [ ] **Step 3: Implement `instructions.py`.**
- [ ] **Step 4: Run the tests and the gate** — expected: pass, green.
- [ ] **Step 5: Commit** — `feat(core): format instructions generated from the declaration`.

---

### Task 6: `meridian docmodel show`, and the documents

**Files:**
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/__init__.py` (module docstring's
  command list, `build_parser`, a new `_docmodel_show`, the dispatch in `main`)
- Test: `apps/meridian-cli/tests/test_docmodel_show_cli.py`
- Modify: `docs/RUNBOOK.md`, `docs/PROJECT.md`, `CHANGELOG.md`,
  `packages/meridian-core/CHANGELOG.md`, `apps/meridian-cli/CHANGELOG.md`,
  `packages/meridian-core/src/meridian/application/__init__.py` (docstring's last sentence)

**Interfaces:**
- Consumes: `load_declaration`, `DeclarationError`, `UnknownDocumentType`,
  `render_template`, `describe_checks`, `output_schema`, `format_instructions`.
- Produces: `meridian docmodel show <type> (--template | --checks | --schema | --instructions) [--declaration-version N]`

  The four flags are a required, mutually exclusive group. `--template` and
  `--instructions` print the text as is; `--checks` prints one line per check; `--schema`
  prints `json.dumps(schema, indent=2)`. Exit 0 on success. Exit 2, with `meridian: ` and
  the error's message on stderr and nothing on stdout, for an undeclared type or an absent
  version. `<type>` is not an argparse `choices` list, because the types come from the
  declaration.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("flag,needle", [("--template", "# Product Requirements Document"), ("--checks", "goals: success_metric is required"), ("--instructions", "You are writing a Product Requirements Document."), ("--schema", '"review_items"')])
def test_show_prints_each_artifact(flag, needle, capsys):
    assert main(["docmodel", "show", "prd", flag]) == 0
    assert needle in capsys.readouterr().out

def test_schema_output_is_json(capsys):
    main(["docmodel", "show", "frd", "--schema"]); json.loads(capsys.readouterr().out)

def test_unknown_type_is_exit_two(capsys):
    assert main(["docmodel", "show", "memo", "--template"]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("meridian: ") and "prd, frd" in err

def test_absent_version_is_exit_two(capsys):
    assert main(["docmodel", "show", "prd", "--template", "--declaration-version", "9"]) == 2
    assert "version 9: not found" in capsys.readouterr().err

def test_one_artifact_flag_is_required():
    with pytest.raises(SystemExit) as e: main(["docmodel", "show", "prd"])
    assert e.value.code == 2
```

- [ ] **Step 2: Run them** — expected: fail, argparse rejects `docmodel` (SystemExit 2 where 0 is expected).
- [ ] **Step 3: Implement the command**, reusing `_could_not_run` for the two exit-2 paths.
- [ ] **Step 4: Run the tests** — expected: pass. Then run
  `uv run meridian docmodel show prd --instructions` and read the output once as its
  reader would; fix any line that is unclear by correcting the generator or `v1.yaml`,
  not the output.
- [ ] **Step 5: Write the documents.**
  - `docs/RUNBOOK.md`: a new section `## Document model (FR-1.16)` after the ingestion
    section: where the declaration is, how to read what it produces (`docmodel show`, the
    four flags), how to change it (edit `v1.yaml` by pull request; from the storage piece on,
    add `v2.yaml` instead), and the `DeclarationError` path format.
  - `docs/PROJECT.md`: the Step 2 row becomes `delivered (<date>)` with one sentence of what
    exists and what is deferred (cross-document checks, version freezing); a row/note for
    the workspace reorganisation (Task 0).
  - `CHANGELOG.md` and the two package changelogs: an `### Added` entry each, plus a
    `### Changed` entry at the root for the workspace reorganisation.
- [ ] **Step 6: Version numbers (D6).** Only if the owner approved: set `version = "0.3.0"`
  in `packages/meridian-core/pyproject.toml` and `apps/meridian-cli/pyproject.toml`,
  run `uv lock`, and say `(0.3.0)` in the two package changelog entries.
- [ ] **Step 7: Run the gate and pre-commit** — expected: green.
- [ ] **Step 8: Commit** — `feat(cli): meridian docmodel show`, then
  `docs: document-model declaration delivered`.

---

## Review record (2026-11-14)

Two independent reviewers (spec-compliance, adversarial) reviewed the whole
branch after Task 6. Spec compliance: delivered, minors only. The adversarial
review could not crash `check_document` but found seven Important
accepts-what-it-shouldn't holes, all fixed on the branch with regression
tests: non-ASCII digits satisfying `\d` (now `re.ASCII`); a section-level
anchor dodging a forced rating (the rule now matches any item of the
section); a forced rating accepted on a `many` tag (now a declaration
error); `covers` accepted on a cross-document ref (now a declaration error);
an explicit `id:` key overriding the YAML mapping key (now a declaration
error); no uniqueness/reserved-name validation on list-form input (now
validators on `Declaration` and `Item`); and the stale meridian-core
README/description left by Task 0. Minors fixed in the same pass: strict
`#<index>` anchor parsing, optional/`many` shape fields in the schema,
empty `narrative`/`structured` omitted from the schema, `block_id`
type-checked, duplicate `ref-uncovered` findings deduped, and the CLI help
no longer names `prd, frd`. Left as a noted follow-up: the pre-existing
duplicate `_matches` definition in `test_package_dependencies.py`.

## After the last task

- This plan executes on PR #23's branch (the owner chose one PR for the design, the
  reorganisation and the implementation). The PR body lists the commits' subjects, D1–D6,
  R1–R6, and the gate's result.
- Not in this plan, by the spec's §5: cross-document checks, the assistants' behaviour,
  storage, blueprint and work-order types, and the test that freezes a merged version.
- Tracked elsewhere (R4): wiring `output_schema` through Tradewind's claude and langchain
  backends before piece 4 — recorded in `authoring-pipeline.md` and PROJECT.md.
