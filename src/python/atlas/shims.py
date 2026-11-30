"""Generated command shims."""

from __future__ import annotations

import os
import shlex
import stat
import sys
from pathlib import Path

from .catalog import CommandRef, command_index
from .config import AtlasConfig
from .paths import AtlasPaths, ensure_dirs

_MARKER = "# atlas-shim: generated"


def _has_marker(path: Path) -> bool:
    return _MARKER.encode() in path.read_bytes()


def _check_shim_target(path: Path) -> None:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise ValueError(f"shim path must be a regular file: {path}")
    if not _has_marker(path):
        raise ValueError(f"refusing to replace non-Atlas shim: {path}")


def _is_generated_shim(path: Path) -> bool:
    return not path.is_symlink() and path.is_file() and _has_marker(path)


def _write_shim(path: Path, command: CommandRef) -> None:
    content = "\n".join(
        (
            "#!/bin/sh",
            _MARKER,
            "set -eu",
            "exec "
            + shlex.quote(sys.executable)
            + " -m atlas.cli run "
            + shlex.quote(command.name)
            + ' "$@"',
            "",
        )
    )
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(content, encoding="utf-8")
    temporary.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    os.replace(temporary, path)


def generate_shims(paths: AtlasPaths, config: AtlasConfig) -> list[str]:
    """Generate one stable shim per discovered command."""
    if paths.shims.is_symlink() or (paths.shims.exists() and not paths.shims.is_dir()):
        raise ValueError(f"shims path must be a directory: {paths.shims}")
    commands = command_index(config)
    for name in commands:
        _check_shim_target(paths.shims / name)
    stale = []
    if paths.shims.is_dir():
        stale = [
            path for path in paths.shims.iterdir()
            if path.name not in commands and _is_generated_shim(path)
        ]

    ensure_dirs(paths)
    for name, command in commands.items():
        target = paths.shims / name
        # The destination may have changed since the batch was checked.
        _check_shim_target(target)
        _write_shim(target, command)
    for path in stale:
        if _is_generated_shim(path):
            path.unlink(missing_ok=True)
    return sorted(commands)
