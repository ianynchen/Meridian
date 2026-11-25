"""Parse a declaration strictly; load one by version from package data.

The YAML's outer shape keys several collections by id (`document_types`,
`criterion_shapes`, `item_kinds`, `ratings`) because that reads best in the
file; the models carry the id on each object because that is what the
generators need. This module is the one place that bridges the two: it injects
each mapping key as the object's `id`, turns YAML's lists into the tuples the
strict models demand, and translates the first `ValidationError` into a
`DeclarationError` whose message starts with the dotted path
(`document_types.saga.sections[0]: unknown key 'requried'`).
"""

import functools
import re
from importlib import resources
from typing import Any

import yaml
from pydantic import ValidationError

from meridian.application.strict_yaml import load_unique
from meridian.domain.docmodel import Declaration

_VERSION_FILE = re.compile(r"v(\d+)\.yaml")

#: The collections whose YAML form is a mapping keyed by id.
_KEYED = {
    "document_types": None,
    "criterion_shapes": "fields",
    "item_kinds": "meaning",
    "ratings": None,
}


class DeclarationError(ValueError):
    """The declaration text is not a valid declaration. The message names the path."""


def parse_declaration(text: str) -> Declaration:
    """Parse and validate declaration YAML. Raises `DeclarationError`, never a guess."""
    try:
        data = load_unique(text)
    except yaml.YAMLError as error:
        raise DeclarationError(str(error)) from error
    if not isinstance(data, dict):
        raise DeclarationError("declaration: must be a mapping")
    prepared, names = _inject_ids(data)
    _fill_tag_values(prepared)
    try:
        return Declaration.model_validate(_tuples(prepared))
    except ValidationError as error:
        raise DeclarationError(_first_error(error, names)) from error


def available_versions() -> tuple[int, ...]:
    """Every declaration version shipped as package data, ascending."""
    found = []
    for entry in resources.files("meridian.domain.docmodel").iterdir():
        match = _VERSION_FILE.fullmatch(entry.name)
        if match is not None:
            found.append(int(match.group(1)))
    return tuple(sorted(found))


def load_declaration(version: int | None = None) -> Declaration:
    """Load one shipped declaration version; `None` means the highest.

    A ratified document is never re-checked against a later version (§3), which
    is why the version is a parameter and the old files stay.
    """
    versions = available_versions()
    if version is None:
        version = versions[-1]
    if version not in versions:
        listed = ", ".join(str(v) for v in versions)
        raise DeclarationError(f"version {version}: not found; available: {listed}")
    return _load_version(version)


@functools.cache  # a shipped file never changes at run time, and a Declaration is frozen
def _load_version(version: int) -> Declaration:
    name = f"v{version}.yaml"
    text = (resources.files("meridian.domain.docmodel") / name).read_text(encoding="utf-8")
    declaration = parse_declaration(text)
    if declaration.version != version:
        raise DeclarationError(f"{name}: declares version {declaration.version}")
    return declaration


def _inject_ids(data: dict[Any, Any]) -> tuple[dict[Any, Any], dict[str, list[str]]]:
    """Turn each id-keyed mapping into a list of objects carrying `id`.

    Returns the transformed data and, per collection, the ids in file order, so
    an error path can say `document_types.saga` where the models see index 0.
    """
    out = dict(data)
    names: dict[str, list[str]] = {}
    for key, scalar_field in _KEYED.items():
        collection = data.get(key)
        if not isinstance(collection, dict):
            continue
        names[key] = [str(k) for k in collection]
        entries = []
        for entry_id, value in collection.items():
            if scalar_field is not None:
                entries.append({"id": entry_id, scalar_field: value})
            elif isinstance(value, dict):
                if "id" in value:
                    # The spread would let an explicit id silently override the
                    # mapping key, and the error paths would then lie about it.
                    raise DeclarationError(f"{key}.{entry_id}: 'id' is injected from the key")
                entries.append({"id": entry_id, **value})
            else:
                entries.append({"id": entry_id, "value": value})
        out[key] = entries
    return out, names


def _fill_tag_values(data: dict[Any, Any]) -> None:
    """Fill each tag with `values_from` from the declared areas, in their order.

    Runs on the raw data because the models are frozen and a tag needs its values
    at construction; the model never sees `values_from` without `values`.
    """
    areas = data.get("quality_areas")
    ids = (
        [a["id"] for a in areas if isinstance(a, dict) and "id" in a]
        if isinstance(areas, list)
        else []
    )
    for doc_type in data.get("document_types") or ():
        sections = doc_type.get("sections") if isinstance(doc_type, dict) else None
        for section in sections if isinstance(sections, list) else ():
            item = section.get("item") if isinstance(section, dict) else None
            fields = item.get("fields") if isinstance(item, dict) else None
            for field in fields if isinstance(fields, list) else ():
                if (
                    not isinstance(field, dict)
                    or field.get("type") != "tag"
                    or field.get("values_from") != "quality_areas"
                ):
                    continue
                where = f"document_types.{doc_type['id']}.sections.{section.get('id')}.{field.get('name')}"
                if field.get("values"):
                    raise DeclarationError(
                        f"{where}: a tag has 'values' or 'values_from', not both"
                    )
                if not ids:
                    raise DeclarationError(f"{where}: 'values_from' needs quality_areas")
                field["values"] = list(ids)


def _tuples(value: Any) -> Any:
    """Lists become tuples, recursively: the models are strict and YAML has no tuple."""
    if isinstance(value, list):
        return tuple(_tuples(entry) for entry in value)
    if isinstance(value, dict):
        return {key: _tuples(entry) for key, entry in value.items()}
    return value


def _first_error(error: ValidationError, names: dict[str, list[str]]) -> str:
    """One message for the first error: `<dotted path>: <reason>`.

    A typo'd key produces two errors — the expected key is missing and the typo
    is unknown. The unknown key is the diagnosis, the missing key only the
    symptom, so an `extra_forbidden` error wins over whatever pydantic lists
    first.
    """
    errors = error.errors()
    first = next((e for e in errors if e["type"] == "extra_forbidden"), errors[0])
    loc = list(first["loc"])
    kind = first["type"]
    if kind in ("extra_forbidden", "missing"):
        key = loc.pop()
        reason = f"unknown key '{key}'" if kind == "extra_forbidden" else f"missing key '{key}'"
    else:
        reason = first["msg"].removeprefix("Value error, ")
    path = _render_path(loc, names)
    return f"{path}: {reason}" if path else reason


def _render_path(loc: list[Any], names: dict[str, list[str]]) -> str:
    rendered = ""
    previous: Any = None
    for part in loc:
        if isinstance(part, int):
            collection = names.get(str(previous), [])
            if previous in names and part < len(collection):
                rendered += f".{collection[part]}" if rendered else collection[part]
            else:
                rendered += f"[{part}]"
        else:
            rendered += f".{part}" if rendered else str(part)
        previous = part
    return rendered
