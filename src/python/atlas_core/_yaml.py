"""Strict YAML file helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


class _StrictLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys."""

    def construct_object(self, node: yaml.Node, deep: bool = False) -> Any:
        if not isinstance(node, yaml.ScalarNode):
            return super().construct_object(node, deep)
        try:
            return super().construct_object(node, deep)
        except (AttributeError, LookupError, OverflowError, ValueError) as exc:
            # PyYAML's scalar constructors can raise built-in exceptions for malformed tags.
            tag = node.tag.rsplit(":", 1)[-1]
            raise yaml.constructor.ConstructorError(None, None, f"invalid {tag} scalar", node.start_mark) from exc


def _construct_mapping(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate YAML key: {key}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping,
)


def load_yaml_file(path: Path) -> Any:
    """Load strict YAML, rejecting duplicate keys."""
    try:
        with path.open("r", encoding="utf-8") as fh:
            # _StrictLoader uses only SafeLoader's constructors.
            return yaml.load(fh, Loader=_StrictLoader)  # noqa: S506
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"file not found: {path}") from exc
    except (yaml.YAMLError, TypeError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
