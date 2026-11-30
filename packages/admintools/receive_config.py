"""Validate and replace one host's Atlas configuration, also callable over SSH."""

import argparse
import difflib
import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def atlas_json(*args: str) -> dict:
    proc = subprocess.run(["atlas", *args], capture_output=True, check=False, timeout=30)
    if proc.returncode:
        raise ValueError(f"atlas {' '.join(args)} failed (exit {proc.returncode})")
    result = json.loads(proc.stdout)
    if not isinstance(result, dict):
        raise TypeError(f"unexpected response to atlas {' '.join(args)}")
    return result


def changes(before: bytes, after: bytes) -> str:
    lines = difflib.unified_diff(
        before.decode("utf-8", errors="backslashreplace").splitlines(keepends=True),
        after.decode("utf-8").splitlines(keepends=True),
        fromfile="current/config.yml",
        tofile="desired/config.yml",
    )
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines
    )


def update(path: Path, data: bytes, *, dry_run: bool) -> dict[str, str]:
    # Lock the stable directory inode. Replacing config.yml changes its inode.
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BlockingIOError("another sync-config holds the configuration directory lock") from None
        try:
            info = path.lstat()
        except FileNotFoundError:
            info = None
        before = b""
        if info is not None:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("config file must be a regular file")
            before = path.read_bytes()
            if before == data:
                return {"status": "unchanged"}

        with TemporaryDirectory(dir=None if dry_run else path.parent, prefix=".sync-config-") as tmp:
            candidate = Path(tmp).absolute() / "config.yml"
            candidate.write_bytes(data)
            proc = subprocess.run(
                ["atlas", "command", "list"],
                env=os.environ | {"ATLAS_CONFIG_FILE": str(candidate)},
                capture_output=True,
                check=False,
                timeout=30,
            )
            if proc.returncode:
                raise ValueError("atlas command list rejected the candidate")
            if dry_run:
                return {"status": "would-update", "diff": changes(before, data)}

            with candidate.open("rb") as file:
                if info is None:
                    os.fchmod(file.fileno(), 0o600)
                else:
                    current = os.fstat(file.fileno())
                    if (current.st_uid, current.st_gid) != (info.st_uid, info.st_gid):
                        os.fchown(file.fileno(), info.st_uid, info.st_gid)
                    os.fchmod(file.fileno(), stat.S_IMODE(info.st_mode))
                    # Preserve ACLs and labels, including the absence of an inherited ACL.
                    source_attrs = set(os.listxattr(path))
                    candidate_attrs = set(os.listxattr(candidate))
                    for name in candidate_attrs - source_attrs:
                        os.removexattr(candidate, name)
                    for name in source_attrs:
                        value = os.getxattr(path, name)
                        if name not in candidate_attrs or os.getxattr(candidate, name) != value:
                            os.setxattr(candidate, name, value)
                os.fsync(file.fileno())
            os.replace(candidate, path)
            os.fsync(directory)
            return {"status": "updated"}
    finally:
        os.close(directory)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("cluster_id")
    parser.add_argument("sha256")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    context = atlas_json("context")
    if context["host"]["id"] != args.host:
        raise ValueError("SSH destination has a different Atlas host ID")
    status = atlas_json("cluster", "status")
    if (status["membership"], status["local_id"], status["cluster_id"]) != (
        "joined",
        args.host,
        args.cluster_id,
    ):
        raise ValueError("SSH destination is not a member of the selected cluster")

    data = sys.stdin.buffer.read()
    if hashlib.sha256(data).hexdigest() != args.sha256:
        raise ValueError("incomplete or incorrect configuration payload")
    result = update(Path(context["paths"]["config_file"]), data, dry_run=args.dry_run)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"sync-config: {exc}", file=sys.stderr)
        sys.exit(1)
