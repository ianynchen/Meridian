"""YAML loading that refuses a repeated mapping key.

`yaml.safe_load` keeps the last of a repeated key and reports nothing, so a second
`cites: []` under an existing `cites:` silently deletes the declaration while the lint
reports a clean corpus. That is the failure mode this subsystem exists to prevent, so
every mapping, at any depth, rejects a repeated key. No field is special-cased: a loader
that named `cites` and `supersedes` would be wrong the next time a field is added.
"""

from typing import Any

import yaml


class DuplicateKeyError(yaml.YAMLError):
    """A mapping repeated a key. `key` is the key as written."""

    def __init__(self, key: object) -> None:
        super().__init__(f"duplicate key {key!r}")
        self.key = key


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        self.flatten_mapping(node)  # resolve `<<` merges first, as SafeLoader does
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            try:
                if key in seen:
                    raise DuplicateKeyError(key)
                seen.add(key)
            except TypeError:
                pass  # unhashable key: the base constructor reports it
        return super().construct_mapping(node, deep=deep)


def load_unique(text: str) -> Any:
    """Parse YAML, raising `DuplicateKeyError` (a `yaml.YAMLError`) on a repeated key."""
    return yaml.load(text, Loader=_UniqueKeyLoader)
