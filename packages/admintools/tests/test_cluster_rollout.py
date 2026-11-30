"""Two atlasd processes, a generated shim and an isolated OpenSSH server."""

import json
import os
import shlex
import shutil
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import pytest


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def spawn(stack, argv, env):
    log = stack.enter_context(tempfile.TemporaryFile())
    proc = subprocess.Popen(argv, env=env, stdout=log, stderr=log)

    def stop():
        proc.terminate()
        proc.wait(timeout=10)

    stack.callback(stop)
    return proc, log


def wait_for(proc, log, ready):
    deadline = time.monotonic() + 15
    while proc.poll() is None and time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.05)
    log.seek(0)
    pytest.fail(f"service did not become ready (exit {proc.poll()}): {log.read().decode()}")


def cluster(env, *args):
    return json.loads(subprocess.check_output(["atlas", "cluster", *args], env=env))


def daemon(stack, root, env):
    etc = Path(env["ATLAS_ETC_DIR"])
    state, runtime = root / "state", root / "run"
    for path in (state, runtime):
        path.mkdir(mode=0o700, parents=True)
    env.update(
        STATE_DIRECTORY=str(state),
        RUNTIME_DIRECTORY=str(runtime),
        ATLAS_CLUSTER_SOCKET=str(runtime / "control.sock"),
    )
    endpoint = f"127.0.0.1:{port()}"
    cfg = etc / "cluster.yml"
    cfg.write_text(
        json.dumps({"bind": endpoint, "advertise": endpoint, "credentials_file": str(etc / "key")})
    )
    proc, log = spawn(stack, ["atlasd", "--config", cfg], env)
    wait_for(proc, log, lambda: (runtime / "control.sock").is_socket())
    return endpoint


def test_joined_cluster_retries_unavailable_ssh(deployment, publish, tmp_path):
    shim, local_config, repo = deployment
    data = b"programs: {}\n"
    revision = publish(repo, data)

    peer = tmp_path / "peer"
    peer_etc = peer / "etc"
    peer_etc.mkdir(parents=True)
    (peer_etc / "host.yml").write_text("version: 1\nhost:\n  id: peer\n")
    peer_config = peer_etc / "config.yml"
    peer_config.write_bytes(local_config.read_bytes())
    peer_home = peer / "home"
    shutil.copytree(Path(os.environ["ATLAS_HOME"]) / "packages", peer_home / "packages")
    peer_env = dict(
        os.environ,
        ATLAS_ETC_DIR=str(peer_etc),
        ATLAS_HOST_FILE=str(peer_etc / "host.yml"),
        ATLAS_HOME=str(peer_home),
        ATLAS_VAR_DIR=str(peer / "var"),
    )
    local_env = os.environ.copy()

    # Keep Unix domain socket names within the kernel's length limit.
    with ExitStack() as stack:
        sockets = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        seed = daemon(stack, sockets / "a", local_env)
        daemon(stack, sockets / "b", peer_env)
        cluster(local_env, "init", "--name", "lab")
        shutil.copy(local_config.parent / "key", peer_etc / "key")
        cluster(peer_env, "join", seed)
        observed = cluster(local_env, "members")["members"]
        assert {m["id"]: m["state"] for m in observed} == {"local": "alive", "peer": "alive"}

        for key in ("hostkey", "identity"):
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", tmp_path / key], check=True
            )
        # sshd checks every ancestor of an absolute AuthorizedKeysFile. The
        # runner's system /tmp is world-writable; keep StrictModes enabled.
        keys = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path.home())))
        authorized = keys / "authorized_keys"
        shutil.copy(tmp_path / "identity.pub", authorized)
        authorized.chmod(0o600)
        ssh_port = port()
        known = tmp_path / "known_hosts"
        known.write_text("peer " + (tmp_path / "hostkey.pub").read_text())
        client = tmp_path / "ssh_config"
        client.write_text(
            f"Host peer\n HostName 127.0.0.1\n Port {ssh_port}\n HostKeyAlias peer\n"
            f" UserKnownHostsFile {known}\n IdentitiesOnly yes\n IdentityFile {tmp_path}/identity\n"
        )
        ssh = shutil.which("ssh")
        wrapper = tmp_path / "ssh"
        wrapper.write_text(f'#!/bin/sh\nexec {shlex.quote(ssh)} -F {shlex.quote(str(client))} "$@"\n')
        wrapper.chmod(0o700)
        local_env["PATH"] = str(tmp_path) + os.pathsep + local_env["PATH"]

        # A real connection refusal must leave the other host's update intact.
        first = subprocess.run([shim], env=local_env, capture_output=True, text=True, check=False)
        assert first.returncode == 1 and "peer\tunconfirmed" in first.stdout, (
            first.stdout,
            first.stderr,
        )
        assert local_config.read_bytes() == data and peer_config.read_bytes() != data

        login = tmp_path / "login"
        variables = (
            "ATLAS_HOME",
            "ATLAS_ETC_DIR",
            "ATLAS_HOST_FILE",
            "ATLAS_VAR_DIR",
            "ATLAS_CLUSTER_SOCKET",
            "PATH",
        )
        login.write_text(
            "#!/bin/sh\n"
            + "".join(f"export {key}={shlex.quote(peer_env[key])}\n" for key in variables)
            + 'exec /bin/sh -c "$SSH_ORIGINAL_COMMAND"\n'
        )
        login.chmod(0o700)
        server = tmp_path / "sshd_config"
        server.write_text(
            f"ListenAddress 127.0.0.1\nPort {ssh_port}\nHostKey {tmp_path}/hostkey\n"
            f"AuthorizedKeysFile {authorized}\nPidFile {tmp_path}/pid\n"
            f"PasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\nForceCommand {login}\n"
        )
        sshd = shutil.which("sshd") or "/usr/sbin/sshd"
        proc, log = spawn(stack, [sshd, "-D", "-e", "-f", server], peer_env)
        wait_for(proc, log, lambda: (tmp_path / "pid").exists())
        for flags, expected in [(("--dry-run",), "would-update"), ((), "updated"), ((), "unchanged")]:
            result = subprocess.run(
                [shim, "--revision", revision, *flags],
                env=local_env,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                log.seek(0)
                pytest.fail(f"{result.stdout}\n{result.stderr}\n{log.read().decode()}")
            assert "local\tunchanged" in result.stdout and f"peer\t{expected}" in result.stdout
            assert (peer_config.read_bytes() == data) == (not flags)
