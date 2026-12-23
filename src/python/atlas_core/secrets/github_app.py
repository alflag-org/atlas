"""Issue repository-scoped GitHub App tokens from host-owned key references."""

import json
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from time import time

from .provider import SecretConfigurationError, SecretProvider, SecretResolutionError


@dataclass(frozen=True)
class GitHubApp:
    client_id: str
    installation_id: int
    repository_id: int

    def __post_init__(self) -> None:
        if not isinstance(self.client_id, str) or not self.client_id.strip():
            raise ValueError
        for value in (self.installation_id, self.repository_id):
            if type(value) is not int or value <= 0:
                raise ValueError

    def issue(self, private_key: str) -> tuple[str, datetime]:
        """Exchange a signed app JWT for read access to one repository."""
        try:
            import jwt
        except ImportError:
            raise SecretConfigurationError("GitHub App dependency is unavailable") from None

        try:
            now = int(time())
            assertion = jwt.encode(
                {"iss": self.client_id, "iat": now - 60, "exp": now + 540},
                private_key,
                algorithm="RS256",
            )
            # A fixed HTTPS origin and no redirect handling keep the JWT on api.github.com.
            with closing(HTTPSConnection("api.github.com", timeout=10)) as connection:
                connection.request(
                    "POST",
                    f"/app/installations/{self.installation_id}/access_tokens",
                    body=json.dumps({
                        "repository_ids": [self.repository_id],
                        "permissions": {"contents": "read"},
                    }),
                    headers={
                        "Accept": "application/vnd.github+json",
                        "Authorization": f"Bearer {assertion}",
                        "Content-Type": "application/json",
                        "User-Agent": "atlas",
                        "X-GitHub-Api-Version": "2026-03-10",
                    },
                )
                with connection.getresponse() as response:
                    if response.status != 201:
                        raise ValueError
                    result = json.load(response)
            token = result["token"]
            if not isinstance(token, str) or not token or any(c.isspace() for c in token):
                raise ValueError
            expires_at = datetime.fromisoformat(result["expires_at"])
            if expires_at <= datetime.now(UTC):
                raise ValueError
            return token, expires_at
        except Exception:
            raise SecretResolutionError("GitHub App token could not be issued") from None


class InstallationTokens:
    """Refresh expiring tokens on access, keeping the source provider's cache."""

    def __init__(self, provider: SecretProvider, apps: dict[str, GitHubApp]) -> None:
        self._provider = provider
        self._apps = apps
        self._tokens: dict[str, tuple[str, datetime]] = {}

    def get(self, name: str) -> str:
        return self.get_many([name])[name]

    def get_many(self, names: list[str]) -> dict[str, str]:
        values = self._provider.get_many(names).copy()
        for name in self._apps.keys() & values.keys():
            cached = self._tokens.get(name)
            if cached is None or cached[1] <= datetime.now(UTC) + timedelta(minutes=1):
                cached = self._apps[name].issue(values[name])
                self._tokens[name] = cached
            values[name] = cached[0]
        return values
