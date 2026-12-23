"""GitHub App mappings must never expose their signing key to callers."""

import io
import json
import sys
import traceback
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import jwt
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from atlas.cli import main
from atlas_core.secrets import (
    SecretConfigurationError,
    SecretResolutionError,
    load_provider,
)
from atlas_core.secrets import github_app as github
from atlas_core.secrets.providers import bitwarden

KEY_ID = "00000000-0000-4000-8000-000000000002"
OTHER_ID = "00000000-0000-4000-8000-000000000003"
NAME = "github.example.release"


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def host(tmp_path, monkeypatch, key):
    path = tmp_path / "secrets.yml"
    monkeypatch.setenv("ATLAS_ETC_DIR", str(tmp_path))
    config = {
        "provider": "bitwarden",
        "config": {
            "region": "us",
            "credential_file": str(tmp_path / "credential"),
            "project_id": "00000000-0000-4000-8000-000000000001",
        },
        "mappings": {
            NAME: {"github_app": {
                "client_id": "example-app",
                "installation_id": 123,
                "repository_id": 456,
                "private_key": {"secret_id": KEY_ID},
            }},
            "other.secret": {"secret_id": OTHER_ID},
        },
    }
    path.write_text(yaml.safe_dump(config))
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    records = {KEY_ID: pem, OTHER_ID: "ordinary"}
    monkeypatch.setattr(bitwarden._Reader, "fetch", lambda _, ids: {i: records[i] for i in ids})
    return path


@pytest.fixture
def connection(monkeypatch):
    client = Mock(spec=github.HTTPSConnection)
    monkeypatch.setattr(github, "HTTPSConnection", Mock(return_value=client))
    return client


def response(token, *, status=201, seconds=3600):
    expires = datetime.now(UTC) + timedelta(seconds=seconds)
    body = io.BytesIO(json.dumps({"token": token, "expires_at": expires.isoformat()}).encode())
    body.status = status
    return body


def test_mixed_mappings_sign_for_one_repository_only(host, key, connection):
    provider = load_provider()
    assert provider.get("other.secret") == "ordinary"
    with pytest.raises(SecretConfigurationError):
        provider.get_many([NAME, "unknown.secret"])
    connection.request.assert_not_called()

    connection.getresponse.side_effect = [response("first")]
    assert provider.get_many([NAME, NAME, "other.secret"]) == {NAME: "first", "other.secret": "ordinary"}
    assert provider.get(NAME) == "first"
    github.HTTPSConnection.assert_called_once_with("api.github.com", timeout=10)
    args, kwargs = connection.request.call_args
    assert args == ("POST", "/app/installations/123/access_tokens")
    assert json.loads(kwargs["body"]) == {
        "repository_ids": [456], "permissions": {"contents": "read"},
    }
    scheme, assertion = kwargs["headers"]["Authorization"].split()
    assert scheme == "Bearer"
    claims = jwt.decode(assertion, key.public_key(), algorithms=["RS256"], issuer="example-app")
    assert 0 < claims["exp"] - claims["iat"] <= 600


def test_refresh_does_not_reuse_an_expiring_token_on_failure(host, connection):
    provider = load_provider()
    connection.getresponse.side_effect = [
        response("first", seconds=45), response("denied", status=403), response("next"),
    ]
    assert provider.get(NAME) == "first"
    with pytest.raises(SecretResolutionError):
        provider.get(NAME)
    assert provider.get(NAME) == "next"


def test_check_prints_only_count_and_sanitized_failures(host, connection, capsys):
    connection.getresponse.side_effect = [response("sensitive"), response("sensitive", status=403)]
    assert main(["secret", "check", NAME]) == 0
    assert capsys.readouterr() == ("secrets: 1/1 available\n", "")
    assert main(["secret", "check", NAME]) == 2
    assert capsys.readouterr() == ("", "atlas: GitHub App token could not be issued\n")


@pytest.mark.parametrize("invalid", [
    {"secret_id": KEY_ID, "github_app": {}},
    {"github_app": {"client_id": "invalid"}},
    {"github_app": {"client_id": "", "installation_id": 123, "repository_id": 456,
                    "private_key": {"secret_id": KEY_ID}}},
    {"github_app": {"client_id": "example-app", "installation_id": True, "repository_id": 456,
                    "private_key": {"secret_id": KEY_ID}}},
])
def test_invalid_app_configuration_fails_before_access(host, invalid):
    raw = yaml.safe_load(host.read_text())
    raw["mappings"][NAME] = invalid
    host.write_text(yaml.safe_dump(raw))
    with pytest.raises(SecretConfigurationError):
        load_provider()


@pytest.mark.parametrize("result", [
    response("sensitive", status=302), response(""), response("expired", seconds=-1),
    response("line\nbreak"), OSError("sensitive"),
])
def test_failed_exchange_never_returns_partial_values_or_diagnostics(host, connection, result):
    connection.getresponse.side_effect = [result]
    try:
        load_provider().get_many(["other.secret", NAME])
    except SecretResolutionError:
        assert "sensitive" not in traceback.format_exc()
    else:
        pytest.fail("accepted a failed exchange")
    connection.close.assert_called_once()


def test_missing_signer_and_bad_key_do_not_send_requests(host, connection, monkeypatch):
    monkeypatch.setattr(bitwarden._Reader, "fetch", lambda _, ids: {KEY_ID: "invalid-key"})
    provider = load_provider()
    with pytest.raises(SecretResolutionError):
        provider.get(NAME)
    monkeypatch.setitem(sys.modules, "jwt", None)
    with pytest.raises(SecretConfigurationError):
        provider.get(NAME)
    connection.request.assert_not_called()
