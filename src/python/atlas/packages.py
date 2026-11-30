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
    from jsonschema.exceptions import ValidationError


@cache
def _v1_validator() -> Draft202012Validator:
    from jsonschema import Draft202012Validator

    resource = files("atlas").joinpath("manifest-v1.schema.json")
    return Draft202012Validator(json.loads(resource.read_text(encoding="utf-8")))


def _validation_message(error: ValidationError, validator: Draft202012Validator) -> str:
    """Select a field diagnostic from the matching runtime branch of v1."""
    if not error.context or not isinstance(error.instance, dict):
        return f"{error.json_path}: {error.message}"
    for cause in error.context:
        branch = error.validator_value[cause.schema_path[0]]
        discriminator = validator.evolve(schema=branch["properties"]["type"])
        if discriminator.is_valid(error.instance.get("type")):
            return f"{cause.json_path}: {cause.message}"
    return f"{error.json_path}.type must be python, perl or native"


def load_manifest(path: Path) -> dict[str, Any]:
    """Read one manifest after the caller has accepted its package identity."""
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
            raise ValueError(_validation_message(error, validator))
        return raw
    except (TypeError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def discover_manifests(directory: Path | None) -> Iterator[Path]:
    """Yield regular manifests from immediate package directories in name order."""
    if directory is None:
        return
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
        yield path
