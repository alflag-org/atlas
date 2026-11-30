"""Generated command shims."""

from __future__ import annotations

import os
import shlex
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .catalog import CommandRef, command_index
from .config import NAME_RE, AtlasConfig
from .paths import AtlasPaths, ensure_dirs

_HEADER = "#!/bin/sh\n# atlas-shim: generated\n"


def _has_marker(path: Path) -> bool:
    with path.open("rb") as stream:
        return stream.read(len(_HEADER)) == _HEADER.encode("ascii")


def _check_shim_target(path: Path) -> None:
    try:
        mode = path.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise ValueError(f"shim path must be a regular file: {path}")
        if not _has_marker(path):
            raise ValueError(f"refusing to replace non-Atlas shim: {path}")
    except FileNotFoundError:
        return


def _is_generated_shim(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode) and _has_marker(path)
    except FileNotFoundError:
        return False


def _write_shim(path: Path, command: CommandRef) -> None:
    invocation = shlex.join([sys.executable, "-m", "atlas.cli", "run", command.name, "--"])
    with NamedTemporaryFile(
        dir=path.parent, prefix=".atlas-shim-", mode="w", encoding="utf-8", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(f'{_HEADER}set -eu\nexec {invocation} "$@"\n')
            stream.flush()
            os.fchmod(stream.fileno(), 0o755)
            _check_shim_target(path)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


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
            if path.name not in commands and NAME_RE.fullmatch(path.name) and _is_generated_shim(path)
        ]

    ensure_dirs(paths)
    for name, command in commands.items():
        _write_shim(paths.shims / name, command)
    for path in stale:
        if _is_generated_shim(path):
            path.unlink(missing_ok=True)
    return sorted(commands)
