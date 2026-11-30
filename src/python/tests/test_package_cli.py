import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from atlas.cli import main

from .support import configure_environment, write_native_command, write_python_command


@pytest.mark.parametrize("argv", [
    ["run", "probe"], ["env", "create", "tool"], ["runtime", "install"], ["shim", "generate"],
])
def test_invalid_manifest_fails_before_initialization(tmp_path, monkeypatch, capsys, argv):
    home, _etc, var = configure_environment(monkeypatch, tmp_path, "{}")
    root = home / "packages/tool"
    root.mkdir(parents=True)
    manifest = root / "manifest.yml"
    manifest.write_text("version: 2")

    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"{manifest}: unsupported manifest version: 2" in captured.err
    assert list(home.iterdir()) == [root.parent]
    assert not var.exists()


@pytest.mark.parametrize(("runtime", "argv", "message"), [
    ("native", ["env", "create", "tool"], "does not use a dependency environment"),
    ("python", ["env", "create", "tool"], "runtime version or executable is not configured"),
    ("python", ["runtime", "install"], "runtime version or executable is not configured"),
    ("python", ["run", "probe"], "runtime version or executable is not configured"),
])
def test_invalid_runtime_request_fails_before_initialization(tmp_path, monkeypatch, capsys, runtime, argv, message):
    home, _etc, var = configure_environment(monkeypatch, tmp_path, "{}")
    root = home / "packages/tool"
    write_python_command(root, "probe")
    (root / "manifest.yml").write_text(f"version: 1\ncommands: {{runtime: {{type: {runtime}}}}}")

    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
    assert list(home.iterdir()) == [root.parent]
    assert not var.exists()


@pytest.mark.parametrize("argv", [["run", "probe"], ["shim", "generate"]])
def test_command_collision_fails_before_initialization(tmp_path, monkeypatch, capsys, argv):
    home, _etc, var = configure_environment(monkeypatch, tmp_path, "{}")
    for name in ("first", "second"):
        root = home / "packages" / name
        write_native_command(root, "probe")
        (root / "manifest.yml").write_text("version: 1\ncommands: {runtime: {type: native}}")

    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "command name collision: probe found in programs: first, second" in captured.err
    assert list(home.iterdir()) == [home / "packages"]
    assert not var.exists()


def test_package_lifecycle_and_isolated_python_dependency(tmp_path, monkeypatch, capfd):
    legacy = tmp_path / "legacy"
    write_native_command(legacy, "old")
    config = (
        f"runtime: {{python: {{executable: {sys.executable}}}}}\n"
        f"programs: {{legacy: {{root: {legacy}, runtime: {{type: native}}}}}}"
    )
    home, _etc, var = configure_environment(monkeypatch, tmp_path, config)
    packages = home / "packages"
    tool = packages / "tool"
    command = write_python_command(
        tool, "probe", "import os, sys\nfrom private_client import value\n"
        "print(os.environ['ATLAS_PROGRAM_NAME'], value, repr(sys.argv[1:]))\n"
        "raise SystemExit(7)\n",
    )
    (tool / "manifest.yml").write_text("version: 1\ncommands: {runtime: {type: python}}")
    api = packages / "client"
    write_native_command(api, "hidden")
    write_python_command(api, "hidden", "raise RuntimeError('imported API package')")
    (api / "manifest.yml").write_text("version: 1")

    assert main(["package", "list"]) == 0
    assert capfd.readouterr().out.splitlines() == ["client", "tool"]
    assert main(["package", "list", "--verbose"]) == 0
    assert capfd.readouterr().out.splitlines() == [f"client\t{api}\t-", f"tool\t{tool}\tpython"]
    assert main(["program", "list"]) == 0
    assert capfd.readouterr().out.splitlines() == ["legacy", "tool"]
    assert main(["command", "list"]) == 0
    assert set(capfd.readouterr().out.splitlines()) == {"old", "probe"}
    assert not (home / "environments").exists()
    assert main(["env", "list"]) == 0
    assert capfd.readouterr().out.split("\t")[0] == "tool"
    assert main(["which", "probe"]) == 0
    assert capfd.readouterr().out.strip() == str(command)

    assert not (home / "shims").exists()
    assert main(["shim", "generate"]) == 0
    assert capfd.readouterr().out.splitlines() == [str(home / "shims/old"), str(home / "shims/probe")]
    assert main(["env", "create", "tool"]) == 0
    environment = Path(capfd.readouterr().out.strip())
    purelib = subprocess.check_output(
        [environment / "bin/python", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    )
    Path(purelib.strip(), "private_client.py").write_text("value = 42\n")
    assert main(["check"]) == 0
    capfd.readouterr()
    args = ["--", "--", "-n", "space value", ""]
    assert main(["run", "probe", "--", *args]) == 7
    output = capfd.readouterr().out
    assert output == f"tool 42 {args!r}\n"
    shim = home / "shims/probe"
    result = subprocess.run(
        [shim, *args], cwd=tmp_path, capture_output=True, text=True, check=False,
        env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])),
    )
    assert (result.returncode, result.stdout) == (7, output)
    records = [json.loads(line) for line in (var / "logs/runs.jsonl").read_text().splitlines()]
    assert [(r["program"], r["command"], r["exit_code"]) for r in records] == [("tool", "probe", 7)] * 2

    tool.rename(tmp_path / "removed")
    assert main(["run", "probe"]) == 2
    assert "unknown command" in capfd.readouterr().err
    assert main(["shim", "generate"]) == 0
    assert not shim.exists() and (home / "shims/old").exists()
    assert environment.exists()


def test_unreadable_command_subtree_preserves_installed_shims(tmp_path, monkeypatch, capsys):
    home, _etc, _var = configure_environment(monkeypatch, tmp_path, "{}")
    root = home / "packages/tool"
    command = write_python_command(root, "group/probe")
    (root / "manifest.yml").write_text("version: 1\ncommands: {runtime: {type: python}}")
    assert main(["shim", "generate"]) == 0
    shim = home / "shims/group-probe"
    original = shim.read_bytes()
    capsys.readouterr()
    scandir = os.scandir

    def deny_subtree(path):
        if Path(path) == command.parent:
            raise PermissionError(f"cannot read {path}")
        return scandir(path)

    monkeypatch.setattr(os, "scandir", deny_subtree)
    for argv in (["command", "list"], ["which", "group-probe"], ["shim", "generate"]):
        assert main(argv) == 2
        captured = capsys.readouterr()
        assert not captured.out and str(command.parent) in captured.err
    assert shim.read_bytes() == original


def test_native_program_migration_and_global_command_collision(tmp_path, monkeypatch, capfd):
    root = tmp_path / "legacy-tool"
    write_native_command(root, "hello", "#!/bin/sh\necho \"$ATLAS_PROGRAM_NAME\"\n")
    home, etc, _var = configure_environment(
        monkeypatch, tmp_path, f"programs: {{tool: {{root: {root}, runtime: {{type: native}}}}}}"
    )
    assert main(["run", "hello"]) == 0
    assert capfd.readouterr().out == "tool\n"
    packages = home / "packages"
    packages.mkdir()
    root = root.rename(packages / "tool")
    (root / "manifest.yml").write_text("version: 1\ncommands: {runtime: {type: native}}")
    (etc / "config.yml").write_text("{}")
    assert main(["run", "hello"]) == 0
    assert capfd.readouterr().out == "tool\n"
    other = tmp_path / "other"
    write_native_command(other, "hello")
    (etc / "config.yml").write_text(f"programs: {{other: {{root: {other}, runtime: {{type: native}}}}}}")
    assert main(["which", "hello"]) == 2
    assert "command name collision: hello found in programs: other, tool" in capfd.readouterr().err
