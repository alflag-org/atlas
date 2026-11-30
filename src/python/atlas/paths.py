"""Filesystem locations and directory provisioning owned by Atlas."""

import stat
from pathlib import Path

from atlas_core.paths import AtlasPaths, get_paths

__all__ = ["AtlasPaths", "ensure_dirs", "get_paths"]


def _require_directory(path: Path) -> None:
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(f"Atlas path must be a directory: {path}")


def ensure_dirs(paths: AtlasPaths) -> None:
    """Check the layout before creating missing Atlas directories."""
    missing = []
    for path in (
        paths.home,
        paths.etc,
        paths.var,
        paths.runtimes,
        paths.runtimes / "python",
        paths.runtimes / "perl",
        paths.environments,
        paths.environments / "python",
        paths.environments / "perl",
        paths.shims,
        paths.launchers,
        paths.logs,
        paths.runtime_state,
        paths.context_dir,
    ):
        try:
            _require_directory(path)
        except FileNotFoundError:
            missing.append(path)
    for path in missing:
        try:
            path.mkdir(parents=True)
        except FileExistsError:
            # Another caller or an overlapping configured path may have created it.
            _require_directory(path)
