from __future__ import annotations

from pathlib import Path

import pytest

from atlas.config import load_config
from atlas.paths import ensure_dirs, get_paths
from atlas.shims import generate_shims

from .support import configure_environment, write_python_command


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
    manual.write_bytes(b"\xffmanual\n")
    stale = paths.shims / "stale"
    stale.write_text("#!/bin/sh\n# atlas-shim: generated\n", encoding="utf-8")
    reclaimed = paths.shims / "reclaimed"
    reclaimed.write_bytes(stale.read_bytes())
    read_bytes = Path.read_bytes

    def read_then_reclaim(path):
        content = read_bytes(path)
        if path == reclaimed:
            reclaimed.write_text("managed by operator\n")
        return content

    monkeypatch.setattr(Path, "read_bytes", read_then_reclaim)

    names = generate_shims(paths, config)

    assert names == ["sample"]
    assert (paths.shims / "sample").stat().st_mode & 0o111
    assert not stale.exists()
    assert manual.read_bytes() == b"\xffmanual\n"
    assert reclaimed.read_text() == "managed by operator\n"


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
    read_bytes = Path.read_bytes

    def deny_stale(path):
        if path == stale:
            raise PermissionError(str(path))
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", deny_stale)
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
    (paths.shims / "sample").write_bytes(b"\xffmanual\n")
    with pytest.raises(ValueError, match="non-Atlas"):
        generate_shims(paths, config)
    assert (paths.shims / "first").read_bytes() == original
    assert (paths.shims / "stale").read_bytes() == original
    assert (paths.shims / "sample").read_bytes() == b"\xffmanual\n"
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
