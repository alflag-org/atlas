"""Synchronize the local host or its Atlas Cluster to one Git revision."""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from receive_config import atlas_json, update


def git(directory: Path, *args: str) -> bytes:
    # The caller may itself be a Git hook or be operating in another worktree.
    env = os.environ.copy()
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        proc = subprocess.run(
            ["git", "--literal-pathspecs", *args],
            cwd=directory,
            env=env,
            capture_output=True,
            check=False,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("Git timed out reading the configuration source") from None
    if proc.returncode:
        # Git diagnostics may echo a repository URL containing credentials.
        raise ValueError(
            f"git {args[0]} failed (exit {proc.returncode}); check the configuration source"
        )
    return proc.stdout


def source(revision: str | None) -> tuple[str, bytes]:
    repo = os.environ.get("SYNC_CONFIG_REPOSITORY")
    if not repo:
        raise ValueError("set SYNC_CONFIG_REPOSITORY to the configuration repository")
    if Path(repo).is_dir():
        repo = str(Path(repo).resolve())
    branch = os.environ.get("SYNC_CONFIG_BRANCH")
    filename = os.environ.get("SYNC_CONFIG_PATH", "config.yml")
    path = PurePosixPath(filename)
    if not path.parts or path.is_absolute() or ".." in path.parts:
        raise ValueError("SYNC_CONFIG_PATH must name a file relative to the repository root")
    with TemporaryDirectory(prefix="sync-config-git-") as tmp:
        database = Path(tmp)
        if revision is None:
            ref = f"refs/heads/{branch}" if branch else "HEAD"
            refs = git(database, "ls-remote", "--exit-code", "--", repo, ref)
            rows = (line.split(b"\t", 1) for line in refs.splitlines())
            advertised = {name: oid for oid, name in rows}
            if ref.encode() not in advertised:
                raise ValueError("configuration branch was not advertised by Git")
            revision = advertised[ref.encode()].decode("ascii")
        if not re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", revision):
            raise ValueError("expected a full Git commit ID")
        commit = revision.lower()
        algorithm = "sha1" if len(commit) == 40 else "sha256"
        git(database, "init", "--bare", f"--object-format={algorithm}")
        git(database, "fetch", "--depth=1", "--no-tags", "--", repo, commit)
        fetched = git(database, "rev-parse", "--verify", "FETCH_HEAD^{commit}").decode("ascii").strip()
        if commit != fetched:
            raise ValueError("Git did not return the requested commit")
        entry = git(database, "ls-tree", "-z", commit, "--", str(path))
        metadata, _, _ = entry.partition(b"\t")
        if not metadata.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError("configuration source must be a regular file in the selected commit")
        blob = metadata.split()[2].decode("ascii")
        return commit, git(database, "cat-file", "blob", blob)


def present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def targets(context: dict) -> tuple[dict | None, dict[str, str]]:
    local = context["host"]["id"]
    explicit = os.environ.get("ATLAS_CLUSTER_SOCKET")
    config = Path(context["paths"]["etc"]) / "cluster.yml"
    if not (explicit or present(config) or present(Path("/run/atlas/cluster/control.sock"))):
        return None, {local: "alive"}
    status = atlas_json("cluster", "status")
    if status["local_id"] != local:
        raise ValueError("local cluster socket belongs to a different Atlas host")
    if status["membership"] in {"left", "uninitialized"}:
        return None, {local: "alive"}
    if status["membership"] != "joined" or not status["cluster_id"]:
        raise ValueError("cannot determine cluster membership")
    snapshot = atlas_json("cluster", "members")
    members = {row["id"]: row["state"] for row in snapshot["members"] if row["state"] != "left"}
    if members.get(local) != "alive":
        raise ValueError("cluster snapshot is missing the active local host")
    return status, members


def remote(host: str, cluster_id: str, data: bytes, *, dry_run: bool) -> dict[str, str]:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", host):
        raise ValueError("host ID is not a valid SSH alias")
    args = [host, cluster_id, hashlib.sha256(data).hexdigest()]
    if dry_run:
        args.append("--dry-run")
    # Only the receiving login chooses ATLAS_HOME and its own destination paths.
    receiver = 'exec python3 -B "${ATLAS_HOME:-/opt/atlas}/packages/admintools/receive_config.py" "$@"'
    command = shlex.join(["sh", "-c", receiver, "receive-config", *args])
    proc = subprocess.run(
        [
            "ssh",
            "-T",
            "-oBatchMode=yes",
            "-oStrictHostKeyChecking=yes",
            "-oConnectTimeout=10",
            "--",
            host,
            command,
        ],
        input=data,
        capture_output=True,
        check=False,
        timeout=90,
    )
    if proc.returncode == 255:
        detail = proc.stderr.decode(errors="replace").strip() or "SSH connection failed"
        raise ConnectionError(detail)
    if proc.returncode:
        message = proc.stderr.decode(errors="replace").strip()
        raise ValueError(message or f"SSH receiver exited {proc.returncode}")
    try:
        reply = json.loads(proc.stdout)
        if reply == {"status": "unchanged"} or (not dry_run and reply == {"status": "updated"}):
            return reply
        if (
            dry_run
            and isinstance(reply, dict)
            and reply.get("status") == "would-update"
            and isinstance(reply.get("diff"), str)
        ):
            return reply
    except ValueError:
        pass
    raise ConnectionError("invalid SSH acknowledgement")


def main() -> int:
    parser = argparse.ArgumentParser(prog="sync-config", description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="validate and show changes without replacing files"
    )
    parser.add_argument("--revision", metavar="SHA", help="use this full Git commit ID")
    args = parser.parse_args()

    context = atlas_json("context")
    cluster, members = targets(context)
    commit, data = source(args.revision)
    scope = f"cluster {cluster['name']}" if cluster else "standalone"
    print(f"{scope}\trevision {commit}\thosts {len(members)}", flush=True)
    complete = True
    for host, state in sorted(members.items()):
        if state != "alive":
            print(f"{host}\tnot-applied\t{state}", flush=True)
            complete = False
            continue
        try:
            if host == context["host"]["id"]:
                result = update(Path(context["paths"]["config_file"]), data, dry_run=args.dry_run)
            else:
                result = remote(host, cluster["cluster_id"], data, dry_run=args.dry_run)
        except (KeyError, OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
            unconfirmed = isinstance(exc, (ConnectionError, subprocess.TimeoutExpired))
            outcome = "unconfirmed" if unconfirmed else "failed"
            print(f"{host}\t{outcome}", flush=True)
            print(f"sync-config: {host}: {exc}", file=sys.stderr)
            complete = False
            continue
        print(f"{host}\t{result['status']}", flush=True)
        if "diff" in result:
            print(result["diff"], end="", flush=True)
    return 0 if complete else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"sync-config: {exc}", file=sys.stderr)
        sys.exit(1)
