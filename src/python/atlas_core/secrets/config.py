"""Load host-owned provider configuration without exposing raw YAML errors."""

import importlib
import re
from pathlib import Path

from atlas_core._yaml import load_yaml_file
from atlas_core.paths import get_paths

from .github_app import GitHubApp, InstallationTokens
from .provider import SecretConfigurationError, SecretProvider


def load_provider(path: Path | None = None) -> SecretProvider:
    """Construct an execution-scoped provider from the Atlas secrets.yml file."""
    path = get_paths().etc / "secrets.yml" if path is None else path
    try:
        raw = load_yaml_file(path)
        if not isinstance(raw, dict) or set(raw) != {"provider", "config", "mappings"}:
            raise ValueError
        name = raw["provider"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            raise ValueError
        if not isinstance(raw["config"], dict) or not isinstance(raw["mappings"], dict):
            raise TypeError
        mappings = raw["mappings"]
        apps = {}
        for logical_name, entry in mappings.items():
            if isinstance(entry, dict) and "github_app" in entry:
                if set(entry) != {"github_app"} or not isinstance(entry["github_app"], dict):
                    raise ValueError
                settings = entry["github_app"].copy()
                mappings[logical_name] = settings.pop("private_key")
                apps[logical_name] = GitHubApp(**settings)
    except Exception:
        raise SecretConfigurationError("invalid secret provider configuration") from None
    try:
        module = importlib.import_module(f"atlas_core.secrets.providers.{name}")
    except ImportError:
        raise SecretConfigurationError("configured secret provider is unavailable") from None
    provider = module.create_provider(raw["config"], mappings)
    return InstallationTokens(provider, apps) if apps else provider
