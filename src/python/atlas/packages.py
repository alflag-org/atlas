"""Discover explicit package manifests under the host's deployment directory."""

from __future__ import annotations

import json
import stat
from collections.abc import Iterator
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from atlas_core._yaml import load_yaml_file

if TYPE_CHECKING:
    from jsonschema import Draft202012Validator


@cache
def _v1_validator() -> Draft202012Validator:
    from jsonschema import Draft202012Validator

    resource = files("atlas").joinpath("manifest-v1.schema.json")
    return Draft202012Validator(json.loads(resource.read_text(encoding="utf-8")))


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        raw = load_yaml_file(path)
        if not isinstance(raw, dict):
            raise TypeError("manifest must be a mapping")
        if type(raw.get("version")) is not int:
            raise TypeError("version must be a YAML integer")
        if raw["version"] != 1:
            raise ValueError(f"unsupported manifest version: {raw['version']}")

        validator = _v1_validator()
        error = next(validator.iter_errors(raw), None)
        if error is not None:
            # For a oneOf failure, report the field in the declared runtime's branch.
            if error.context and isinstance(error.instance, dict):
                for cause in error.context:
                    branch = error.validator_value[cause.schema_path[0]]
                    if validator.evolve(schema=branch["properties"]["type"]).is_valid(
                        error.instance.get("type")
                    ):
                        error = cause
                        break
                else:
                    raise ValueError(f"{error.json_path}.type must be python, perl or native")
            raise ValueError(f"{error.json_path}: {error.message}")
        return raw
    except (TypeError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def discover_manifests(directory: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Yield regular manifests from immediate package directories in name order."""
    directory = directory.absolute()
    try:
        mode = directory.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(mode):
        raise ValueError(f"packages path must be a real directory: {directory}")
    for root in sorted(directory.iterdir()):
        mode = root.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise ValueError(f"package root must not be a symlink: {root}")
        if not stat.S_ISDIR(mode):
            continue
        path = root / "manifest.yml"
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(mode):
            raise ValueError(f"manifest must be a regular file: {path}")
        yield path, _load_manifest(path)
