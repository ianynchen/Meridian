"""YAML loading that refuses a repeated mapping key.

`yaml.safe_load` keeps the last of a repeated key and reports nothing, so a second
`cites: []` under an existing `cites:` silently deletes the declaration while the lint
reports a clean corpus. That is the failure mode this subsystem exists to prevent, so
every mapping, at any depth, rejects a repeated key. No field is special-cased: a loader
that named `cites` and `supersedes` would be wrong the next time a field is added -- and
`<<` is a key like any other, so a mapping carries at most one of those too.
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
        # Scan the raw node *before* flattening. `<<: *base` merges keys the mapping then
        # overrides explicitly (explicit wins); that is a merge, not a duplicate. Flattening
        # first would make every override look like one.
        seen: set[Any] = set()
        merged = False
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                # One `<<` per mapping, as YAML 1.1 has it: merging several bases is spelt
                # `<<: [*a, *b]`. PyYAML accepts a repeat and merges both, so which base
                # wins is decided by file order and nothing says so -- the same quiet
                # discard this loader exists to refuse.
                if merged:
                    raise DuplicateKeyError(key_node.value)
                merged = True
                continue
            key = self.construct_object(key_node, deep=True)
            try:
                if key in seen:
                    raise DuplicateKeyError(key)
                seen.add(key)
            except TypeError:
                pass  # unhashable key: the base constructor reports it
        self.flatten_mapping(node)
        return super().construct_mapping(node, deep=deep)


def load_unique(text: str) -> Any:
    """Parse YAML, raising `DuplicateKeyError` (a `yaml.YAMLError`) on a repeated key."""
    return yaml.load(text, Loader=_UniqueKeyLoader)
