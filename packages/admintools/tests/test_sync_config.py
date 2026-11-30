"""Exercise the public shim, Git selection, membership policy and receive path."""

import fcntl
import hashlib
import io
import os
import subprocess
import sys

import pytest
import receive_config
import sync_config


def run(*command, **kwargs):
    return subprocess.run(command, check=False, capture_output=True, **kwargs)


def test_shim_dry_run_apply_retry_and_reject(deployment, publish):
    shim, config, repo = deployment
    data = b'runtime:\n  python:\n    version: "3.13"'
    original = config.read_bytes()
    config.chmod(0o640)
    os.setxattr(config, "user.sync-test", b"keep")
    revision = publish(repo, data)
    dry = run(shim, "--dry-run", text=True)
    assert dry.returncode == 0, dry.stderr
    assert revision in dry.stdout and "local\twould-update" in dry.stdout
    assert "-{}" in dry.stdout and '+    version: "3.13"' in dry.stdout
    assert "\\ No newline at end of file" in dry.stdout
    assert config.read_bytes() == original
    assert run(shim).returncode == 0
    assert config.read_bytes() == data and config.stat().st_mode & 0o777 == 0o640
    assert os.getxattr(config, "user.sync-test") == b"keep"
    inode = config.stat().st_ino
    assert "local\tunchanged" in run(shim, text=True).stdout
    assert config.stat().st_ino == inode
    publish(repo, b"unsupported: true\n")
    invalid = run(shim, text=True)
    assert invalid.returncode != 0 and "rejected the candidate" in invalid.stderr
    assert config.read_bytes() == data
    assert run(shim, "--revision", revision).returncode == 0
    assert sorted(p.name for p in config.parent.iterdir()) == ["config.yml", "host.yml"]


def test_selected_branch_path_and_missing_source(deployment, publish, monkeypatch):
    shim, config, repo = deployment
    publish(repo, b"{}\n")
    subprocess.run(["git", "switch", "-qc", "production"], cwd=repo, check=True)
    revision = publish(repo, b"programs: {}\n", "atlas/config.yml")
    subprocess.run(["git", "switch", "-q", "desired"], cwd=repo, check=True)
    monkeypatch.setenv("SYNC_CONFIG_BRANCH", "production")
    monkeypatch.setenv("SYNC_CONFIG_PATH", "atlas/config.yml")
    assert sync_config.source(None) == (revision, b"programs: {}\n")
    for path in ("missing", "../config.yml", "/etc/atlas/config.yml"):
        monkeypatch.setenv("SYNC_CONFIG_PATH", path)
        assert run(shim).returncode != 0
    assert config.read_bytes() == b"{}\n"
    monkeypatch.delenv("SYNC_CONFIG_REPOSITORY")
    assert b"SYNC_CONFIG_REPOSITORY" in run(shim).stderr


def test_configured_cluster_unavailable_stops_before_writes(deployment, publish, monkeypatch):
    shim, config, repo = deployment
    publish(repo, b"programs: {}\n")
    monkeypatch.setenv("ATLAS_CLUSTER_SOCKET", str(config.parent / "absent.sock"))
    assert run(shim).returncode != 0
    monkeypatch.delenv("ATLAS_CLUSTER_SOCKET")
    (config.parent / "cluster.yml").touch()
    assert run(shim).returncode != 0
    assert config.read_bytes() == b"{}\n"


def test_reject_non_regular_destination_and_serialize_updates(deployment):
    _, config, _ = deployment
    config.unlink()
    config.symlink_to(config.parent / "host.yml")
    with pytest.raises(ValueError, match="regular file"):
        receive_config.update(config, b"{}\n", dry_run=False)
    config.unlink()
    lock = os.open(config.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            receive_config.update(config, b"{}\n", dry_run=False)
    finally:
        os.close(lock)
    assert not config.exists()
    assert receive_config.update(config, b"{}\n", dry_run=False) == {"status": "updated"}
    assert config.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("membership", ["uninitialized", "left"])
def test_standalone_membership(monkeypatch, tmp_path, membership):
    monkeypatch.setenv("ATLAS_CLUSTER_SOCKET", str(tmp_path / "socket"))
    monkeypatch.setattr(
        sync_config, "atlas_json", lambda *args: {"membership": membership, "local_id": "local"}
    )
    assert sync_config.targets({"host": {"id": "local"}, "paths": {"etc": str(tmp_path)}}) == (
        None,
        {"local": "alive"},
    )


def test_one_snapshot_one_revision_and_all_results(deployment, publish, monkeypatch, capsys):
    _, config, repo = deployment
    data = b"programs: {}\n"
    revision = publish(repo, data)
    context = {"host": {"id": "local"}, "paths": {"etc": str(config.parent), "config_file": str(config)}}
    status = {"membership": "joined", "local_id": "local", "cluster_id": "test", "name": "lab"}
    states = {
        "bad peer": "alive",
        "b": "alive",
        "dead": "unreachable",
        "former": "left",
        "local": "alive",
        "suspect": "suspect",
        "restored": "unknown",
        "z": "alive",
    }
    calls = []

    def query(*args):
        calls.append(args)
        if args == ("context",):
            return context
        if args == ("cluster", "status"):
            return status
        assert args == ("cluster", "members")
        return {"members": [{"id": host, "state": state} for host, state in states.items()]}

    ssh = sync_config.remote

    def deliver(host, cluster_id, content, *, dry_run):
        assert content == data
        if host == "b":
            publish(repo, b"runtime: {}\n")
            raise OSError("connection lost")
        if host == "z":
            return {"status": "updated"}
        return ssh(host, cluster_id, content, dry_run=dry_run)

    monkeypatch.setattr(sys, "argv", ["sync-config"])
    monkeypatch.setattr(sync_config, "atlas_json", query)
    monkeypatch.setattr(sync_config, "remote", deliver)
    monkeypatch.setenv("ATLAS_CLUSTER_SOCKET", str(config.parent / "socket"))
    assert sync_config.main() == 1
    out, err = capsys.readouterr()
    assert calls.count(("cluster", "members")) == 1
    assert revision in out and "hosts 7" in out and "former" not in out
    for host, state in states.items():
        if state in {"unreachable", "suspect", "unknown"}:
            assert f"{host}\tnot-applied\t{state}" in out
    assert "b\tfailed" in out and "valid SSH alias" in err
    assert "z\tupdated" in out and config.read_bytes() == data


@pytest.mark.parametrize("fault", ["host", "cluster", "truncated"])
def test_receiver_rejects_wrong_target_or_incomplete_input(deployment, monkeypatch, fault):
    _, config, _ = deployment
    data = b"programs: {}\n"
    context = {"host": {"id": "local"}, "paths": {"config_file": str(config)}}
    status = {"membership": "joined", "local_id": "local", "cluster_id": "lab"}
    monkeypatch.setattr(
        receive_config, "atlas_json", lambda *args: context if args == ("context",) else status
    )
    host = "other" if fault == "host" else "local"
    cluster = "other" if fault == "cluster" else "lab"
    monkeypatch.setattr(sys, "argv", ["receive", host, cluster, hashlib.sha256(data).hexdigest()])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data[:2])))
    with pytest.raises(
        ValueError,
        match={"host": "host ID", "cluster": "selected cluster", "truncated": "payload"}[fault],
    ):
        receive_config.main()
    assert config.read_bytes() == b"{}\n"


@pytest.mark.parametrize("code,stdout", [(255, b""), (0, b""), (0, b'{"status":"updated"}')])
def test_unknown_transfer_result_is_not_success(monkeypatch, code, stdout):
    def ssh(args, **kwargs):
        assert "-oStrictHostKeyChecking=yes" in args and args[-2] == "node.example.test"
        return subprocess.CompletedProcess(args, code, stdout, b"")

    monkeypatch.setattr(subprocess, "run", ssh)
    with pytest.raises(ConnectionError):
        sync_config.remote("node.example.test", "lab", b"{}\n", dry_run=True)
