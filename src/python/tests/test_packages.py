from __future__ import annotations

import json
import os
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator

from atlas.config import load_config
from atlas.runtime import selection


def write_manifest(packages, name, text):
    root = packages / name
    root.mkdir(parents=True)
    manifest = root / "manifest.yml"
    manifest.write_text(text, encoding="utf-8")
    return manifest


@pytest.mark.parametrize(
    ("declaration", "valid"),
    [
        ({}, True),
        ({"commands": {"runtime": {"type": "python"}}}, True),
        ({"commands": {"runtime": {"type": "perl", "environment": "tool-2", "version": "5.40.0"}}}, True),
        ({"commands": {"runtime": {"type": "native"}}}, True),
        ({"name": "extra"}, False),
        ({"commands": {}}, False),
        ({"commands": None}, False),
        ({"commands": {"runtime": None}}, False),
        ({"commands": {"runtime": {}, "extra": True}}, False),
        ({"commands": {"runtime": {}}}, False),
        ({"commands": {"runtime": {"type": "other"}}}, False),
        ({"commands": {"runtime": {"type": "native", "version": "system"}}}, False),
        ({"commands": {"runtime": {"type": "native", "environment": "tool"}}}, False),
        ({"commands": {"runtime": {"type": "perl", "environment": "atlas"}}}, False),
        ({"commands": {"runtime": {"type": "python", "environment": "tool\n"}}}, False),
        ({"commands": {"runtime": {"type": "python", "version": " 3.13"}}}, False),
        ({"commands": {"runtime": {"type": "perl", "version": "configured"}}}, False),
        ({"commands": {"runtime": {"type": "perl", "version": 5.4}}}, False),
        ({"commands": {"runtime": {"type": "python", "executable": "/bin/python"}}}, False),
    ],
)
def test_frozen_v1_contract(tmp_path, declaration, valid):
    schema = json.loads(files("atlas").joinpath("manifest-v1.schema.json").read_text())
    data = {"version": 1, **declaration}
    assert Draft202012Validator(schema).is_valid(data) is valid
    host = tmp_path / "config.yml"
    host.write_text("{}")
    directory = tmp_path / "packages"
    manifest = write_manifest(directory, "tool", json.dumps(data))
    if valid:
        assert load_config(host, packages_dir=directory).packages == {"tool": manifest.parent}
    else:
        with pytest.raises(ValueError) as error:
            load_config(host, packages_dir=directory)
        assert str(manifest) in str(error.value)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("[]", "must be a mapping"),
        ("{}", "version must be a YAML integer"),
        ("version: 1.0", "version must be a YAML integer"),
        ("version: true", "version must be a YAML integer"),
        ("version: '1'", "version must be a YAML integer"),
        ("version: 2", "unsupported manifest version: 2"),
        ("version: !!bool maybe", "invalid bool scalar"),
        ("version: 1\ncommands: {runtime: {type: !!timestamp unknown}}", "invalid timestamp scalar"),
        ("version: 1\nversion: 1", "duplicate YAML key"),
        ("version: 1\ncommands: {runtime: {type: native, type: perl}}", "duplicate YAML key"),
        ("version: 1\n---\nversion: 1", "expected a single document"),
        ("version: 1\ncommands: {runtime: {type: python, version: 3.13}}", "$.commands.runtime.version"),
        ("version: 1\ncommands: {runtime: {type: native, environment: extra}}", "environment"),
    ],
)
def test_manifest_diagnostics_include_source(tmp_path, source, message):
    manifest = write_manifest(tmp_path / "packages", "tool", source)
    host = tmp_path / "config.yml"
    host.write_text("{}")
    with pytest.raises(ValueError) as error:
        load_config(host, packages_dir=manifest.parent.parent)
    assert str(manifest) in str(error.value)
    assert message in str(error.value)


def test_only_immediate_manifests_are_discovered(tmp_path):
    host = tmp_path / "config.yml"
    host.write_text("{}")
    directory = tmp_path / "packages"
    assert not load_config(host, packages_dir=directory).packages
    directory.mkdir()
    (directory / "notes.txt").touch()
    write_manifest(directory / "checkout", "nested", "version: 1")
    assert not load_config(host, packages_dir=directory).packages
    bad = write_manifest(directory, "invalid_name", "version: 2")
    with pytest.raises(ValueError, match="invalid package") as error:
        load_config(host, packages_dir=directory)
    assert str(bad) in str(error.value)


def test_package_directories_and_manifests_reject_links_and_special_files(tmp_path):
    host = tmp_path / "config.yml"
    host.write_text("{}")
    directory = tmp_path / "packages"
    directory.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="packages path"):
        load_config(host, packages_dir=directory)
    directory.unlink()
    directory.mkdir()
    root = directory / "tool"
    root.symlink_to(tmp_path)
    with pytest.raises(ValueError, match="package root"):
        load_config(host, packages_dir=directory)
    root.unlink()
    root.mkdir()
    manifest = root / "manifest.yml"
    manifest.symlink_to(host)
    with pytest.raises(ValueError, match="regular file"):
        load_config(host, packages_dir=directory)
    manifest.unlink()
    os.mkfifo(manifest)
    with pytest.raises(ValueError, match="regular file"):
        load_config(host, packages_dir=directory)


def test_name_and_environment_conflicts_include_all_sources(tmp_path):
    host = tmp_path / "config.yml"
    host.write_text("programs: {inline: {root: /srv/tool, runtime: {type: python}}}")
    directory = tmp_path / "packages"
    manifest = write_manifest(directory, "inline", "version: 2")
    with pytest.raises(ValueError, match="duplicate registration for inline") as error:
        load_config(host, packages_dir=directory)
    assert str(host) in str(error.value) and str(manifest) in str(error.value)
    manifest.parent.rename(directory / "discovered")
    (directory / "discovered/manifest.yml").write_text(
        "version: 1\ncommands: {runtime: {type: python, environment: inline}}"
    )
    write_manifest(directory, "later", "version: 2")
    with pytest.raises(ValueError, match="multiple programs: inline, discovered"):
        load_config(host, packages_dir=directory)


def test_same_package_inherits_each_host_runtime(tmp_path):
    directory = tmp_path / "packages"
    write_manifest(directory, "tool", "version: 1\ncommands: {runtime: {type: python}}")
    for version in ("3.12", "3.14"):
        host = tmp_path / f"host-{version}.yml"
        host.write_text(f"runtime: {{python: {{version: '{version}'}}}}")
        config = load_config(host, packages_dir=directory)
        program = config.programs["tool"]
        assert selection(config, program).version == version
        assert program.runtime.environment == "tool"
