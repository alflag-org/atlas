"""Isolated installed host, Git source, and public shim for package tests."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    for key in os.environ.copy():
        if key.startswith(("ATLAS_", "SYNC_CONFIG_")):
            monkeypatch.delenv(key)
    etc = tmp_path / "etc"
    home = tmp_path / "home"
    etc.mkdir()
    monkeypatch.setenv("ATLAS_HOME", str(home))
    monkeypatch.setenv("ATLAS_ETC_DIR", str(etc))
    monkeypatch.setenv("ATLAS_VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setenv("ATLAS_HOST_FILE", str(etc / "host.yml"))
    (etc / "host.yml").write_text("version: 1\nhost:\n  id: local\n")
    (etc / "config.yml").write_text("{}\n")
    shutil.copytree(
        PACKAGE, home / "packages/admintools", ignore=shutil.ignore_patterns("tests", "__pycache__")
    )
    subprocess.run(["atlas", "shim", "generate"], check=True, capture_output=True)
    repo = tmp_path / "git"
    subprocess.run(["git", "init", "-q", "-b", "desired", repo], check=True)
    monkeypatch.setenv("SYNC_CONFIG_REPOSITORY", str(repo))
    return home / "shims/sync-config", etc / "config.yml", repo


@pytest.fixture
def publish():
    def commit(repo, content, path="config.yml"):
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        subprocess.run(["git", "add", "--", path], cwd=repo, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.org",
                "commit",
                "-qm",
                "config",
            ],
            cwd=repo,
            check=True,
        )
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

    return commit
