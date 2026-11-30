from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from atlas import shims
from atlas.config import load_config
from atlas.paths import ensure_dirs, get_paths
from atlas.shims import generate_shims

from .support import configure_environment, write_native_command, write_python_command


def test_generate_shims_replaces_stale_and_preserves_non_atlas_files(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "program"
    write_python_command(root)
    config_path = tmp_path / "config.yml"
    config_path.write_text(
        f"programs:\n  tool:\n    root: {root}\n    runtime:\n      type: python\n      environment: tool\n",
        encoding="utf-8",
    )
    config = load_config(config_path)
    paths = get_paths(
        {
            "ATLAS_HOME": str(tmp_path / "atlas"),
            "ATLAS_ETC_DIR": str(tmp_path / "etc"),
            "ATLAS_VAR_DIR": str(tmp_path / "var"),
        }
    )
    ensure_dirs(paths)
    manual = paths.shims / "manual"
    manual.write_bytes(b"#!/bin/sh\n# Notes about '# atlas-shim: generated'.\n\xffmanual\n")
    stale = paths.shims / "stale"
    stale.write_text("#!/bin/sh\n# atlas-shim: generated\n", encoding="utf-8")
    reclaimed = paths.shims / "reclaimed"
    reclaimed.write_bytes(stale.read_bytes())
    removed = paths.shims / "removed"
    removed.write_bytes(stale.read_bytes())
    (paths.shims / "unrelated").mkdir()
    has_marker = shims._has_marker

    def read_then_reclaim(path):
        generated = has_marker(path)
        if path == reclaimed:
            reclaimed.write_text("managed by operator\n")
        if path == removed:
            removed.unlink()
        return generated

    monkeypatch.setattr(shims, "_has_marker", read_then_reclaim)

    names = generate_shims(paths, config)

    assert names == ["sample"]
    assert (paths.shims / "sample").stat().st_mode & 0o111
    assert not stale.exists()
    assert manual.read_bytes().endswith(b"\xffmanual\n")
    assert reclaimed.read_text() == "managed by operator\n"
    assert not removed.exists()


def test_unreadable_stale_candidate_fails_before_writing(tmp_path, monkeypatch):
    root = tmp_path / "program"
    write_python_command(root)
    home, etc, var = configure_environment(
        monkeypatch, tmp_path, f"programs: {{tool: {{root: {root}, runtime: {{type: python}}}}}}"
    )
    directory = home / "shims"
    directory.mkdir(parents=True)
    stale = directory / "stale"
    stale.touch()
    has_marker = shims._has_marker

    def deny_stale(path):
        if path == stale:
            raise PermissionError(str(path))
        return has_marker(path)

    monkeypatch.setattr(shims, "_has_marker", deny_stale)
    with pytest.raises(PermissionError, match="stale"):
        generate_shims(get_paths(), load_config(etc / "config.yml"))
    assert list(directory.iterdir()) == [stale]
    assert not var.exists()


def test_shim_generation_rejects_manual_collision_before_any_write(tmp_path: Path) -> None:
    root = tmp_path / "program"
    write_python_command(root, "first")
    write_python_command(root, "new")
    write_python_command(root)
    config_path = tmp_path / "config.yml"
    config_path.write_text(
        f"programs:\n  tool:\n    root: {root}\n    runtime:\n      type: python\n      environment: tool\n",
        encoding="utf-8",
    )
    config = load_config(config_path)
    paths = get_paths(
        {
            "ATLAS_HOME": str(tmp_path / "atlas"),
            "ATLAS_ETC_DIR": str(tmp_path / "etc"),
            "ATLAS_VAR_DIR": str(tmp_path / "var"),
        }
    )
    paths.shims.mkdir(parents=True)
    original = b"#!/bin/sh\n# atlas-shim: generated\nexit 42\n"
    (paths.shims / "first").write_bytes(original)
    (paths.shims / "stale").write_bytes(original)
    manual = b"#!/bin/sh\n# atlas-shim: generated example\necho manual\n"
    (paths.shims / "sample").write_bytes(manual)
    with pytest.raises(ValueError, match="non-Atlas"):
        generate_shims(paths, config)
    assert (paths.shims / "first").read_bytes() == original
    assert (paths.shims / "stale").read_bytes() == original
    assert (paths.shims / "sample").read_bytes() == manual
    assert not (paths.shims / "new").exists()
    assert not paths.var.exists()

    for path in paths.shims.iterdir():
        path.unlink()
    paths.shims.rmdir()
    paths.shims.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ValueError, match="shims path"):
        generate_shims(paths, config)


def test_shim_generation_rejects_directory_at_command_path(tmp_path: Path) -> None:
    root = tmp_path / "program"
    write_python_command(root)
    config_path = tmp_path / "config.yml"
    config_path.write_text(
        f"programs:\n  tool:\n    root: {root}\n    runtime:\n      type: python\n      environment: tool\n",
        encoding="utf-8",
    )
    paths = get_paths(
        {
            "ATLAS_HOME": str(tmp_path / "atlas"),
            "ATLAS_ETC_DIR": str(tmp_path / "etc"),
            "ATLAS_VAR_DIR": str(tmp_path / "var"),
        }
    )
    ensure_dirs(paths)
    (paths.shims / "sample").mkdir()
    with pytest.raises(ValueError, match="regular file"):
        generate_shims(paths, load_config(config_path))


def test_full_length_shim_survives_overlapping_generators_and_failed_refresh(tmp_path, monkeypatch):
    root = tmp_path / "program"
    name = "x" * os.pathconf(tmp_path, "PC_NAME_MAX")
    write_native_command(root, name)
    _home, etc, _var = configure_environment(
        monkeypatch, tmp_path, f"programs: {{tool: {{root: {root}, runtime: {{type: native}}}}}}"
    )
    paths, config = get_paths(), load_config(etc / "config.yml")
    staged, resume = Event(), Event()
    replace = os.replace

    def pause_first(source, destination):
        if not staged.is_set():
            staged.set()
            assert resume.wait(10)
        replace(source, destination)

    with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as patch:
        patch.setattr(shims.os, "replace", pause_first)
        first = pool.submit(generate_shims, paths, config)
        try:
            assert staged.wait(10)
            assert generate_shims(paths, config) == [name]
        finally:
            resume.set()
        assert first.result() == [name]
    target = paths.shims / name
    assert list(paths.shims.iterdir()) == [target]
    assert os.access(target, os.X_OK)

    def fail_replace(source, destination):
        raise OSError("replacement failed")

    with monkeypatch.context() as patch:
        patch.setattr(shims.os, "replace", fail_replace)
        with pytest.raises(OSError, match="replacement failed"):
            generate_shims(paths, config)
    assert list(paths.shims.iterdir()) == [target]
    assert generate_shims(paths, config) == [name]
