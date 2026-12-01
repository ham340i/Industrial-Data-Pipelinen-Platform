# AI contribution: 50% or more AI-generated
"""Schema, secret isolation and probe lifecycle regressions for #135."""

import os
import socket
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from typing import Any
from unittest.mock import MagicMock

import psycopg
import pytest
from pydantic import ValidationError

from app.connections.errors import ConnectionTestError, classify_failure
from app.connections.service import probe_connection, resolve_secret
from app.schemas.connections import PostgresConnectionSettings

SYNTHETIC_SECRET = "synthetic-only-quote'\\-connection-probe"
PAYLOAD: dict[str, Any] = {
    "host": "localhost",
    "port": 5432,
    "database": "synthetic",
    "user": "reader",
    "secret_ref": "env:LPS_SECRET_TEST_DB",
    "sslmode": "disable",
}


@pytest.fixture
def connection_settings(monkeypatch: pytest.MonkeyPatch) -> PostgresConnectionSettings:
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.setenv("LPS_SECRET_TEST_DB", SYNTHETIC_SECRET)
    return PostgresConnectionSettings.model_validate(PAYLOAD)


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    connect = MagicMock()
    connect.return_value.__enter__.return_value = connect.return_value
    cursor = connect.return_value.cursor.return_value
    cursor.__enter__.return_value = cursor
    cursor.fetchone.return_value = (1,)
    monkeypatch.setattr("app.connections.service.psycopg.connect", connect)
    first, second = socket.socketpair()
    try:
        connect.return_value.fileno.return_value = first.fileno()
        yield connect
    finally:
        first.close()
        second.close()


@pytest.mark.parametrize("host", ["localhost", "db.example.org", "127.0.0.1", "::1"])
def test_valid_single_host_and_secure_default(host: str):
    payload = {**PAYLOAD, "host": host}
    del payload["sslmode"]
    assert PostgresConnectionSettings.model_validate(payload).sslmode == "verify-full"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("host", ""),
        ("host", "db1,db2"),
        ("host", "/tmp/socket"),
        ("host", "postgresql://user:private@host/db"),
        ("host", "host port=9"),
        ("host", "fe80::1%en0"),
        ("host", "-bad.example"),
        ("host", "a" * 64 + ".example"),
        ("host", "host\n"),
        ("port", 0),
        ("port", 65536),
        ("port", True),
        ("port", "5432"),
        ("database", "host=attacker"),
        ("database", "postgresql://attacker/db"),
        ("database", "x" * 64),
        ("user", ""),
        ("user", "reader\n"),
        ("secret_ref", "env:HOME"),
        ("secret_ref", "env:PGPASSWORD"),
        ("secret_ref", "env:LPS_SECRET_"),
        ("secret_ref", "env:LPS_SECRET_lower"),
        ("secret_ref", "file:/tmp/password"),
        ("secret_ref", "inline-password"),
        ("secret_ref", "env:LPS_SECRET_TEST_DB\n"),
        ("sslmode", "prefer"),
        ("sslmode", "allow"),
        ("sslmode", "invalid"),
        ("password", SYNTHETIC_SECRET),
        ("dsn", "postgresql://private@host/db"),
        ("sslrootcert", "/private/ca.pem"),
        ("options", "-c role=admin"),
    ],
)
def test_invalid_or_credential_bearing_settings_are_refused(field: str, value: Any):
    with pytest.raises(ValidationError):
        PostgresConnectionSettings.model_validate({**PAYLOAD, field: value})


def test_secret_is_read_on_every_probe_and_has_masked_repr(
    connection_settings: PostgresConnectionSettings, monkeypatch: pytest.MonkeyPatch
):
    first = resolve_secret(connection_settings)
    assert first.get_secret_value() == SYNTHETIC_SECRET
    assert SYNTHETIC_SECRET not in repr(first)
    monkeypatch.setenv("LPS_SECRET_TEST_DB", "synthetic-rotated")
    assert resolve_secret(connection_settings).get_secret_value() == "synthetic-rotated"
    assert SYNTHETIC_SECRET not in connection_settings.model_dump_json()


@pytest.mark.parametrize("value", [None, "", "x" * 4097])
def test_missing_or_invalid_secret_fails_before_connect(
    connection_settings: PostgresConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
    driver: MagicMock,
    value: str | None,
):
    if value is None:
        monkeypatch.delenv("LPS_SECRET_TEST_DB")
    else:
        monkeypatch.setenv("LPS_SECRET_TEST_DB", value)
    with pytest.raises(ConnectionTestError, match="postgres_secret_unavailable"):
        probe_connection(connection_settings)
    driver.assert_not_called()


def test_probe_uses_explicit_parameters_constant_query_and_closes(
    connection_settings: PostgresConnectionSettings, driver: MagicMock
):
    probe_connection(connection_settings)
    args, kwargs = driver.call_args
    assert not args
    assert kwargs == {
        "host": "localhost",
        "port": 5432,
        "dbname": "synthetic",
        "user": "reader",
        "password": SYNTHETIC_SECRET,
        "sslmode": "disable",
        "connect_timeout": 5,
        "application_name": "local-pipeline-studio-connection-test",
        "options": "-c default_transaction_read_only=on -c statement_timeout=2000",
        "gssencmode": "disable",
        "require_auth": "scram-sha-256",
        "passfile": os.devnull,
        "autocommit": True,
    }
    connection = driver.return_value
    connection.cursor.return_value.execute.assert_called_once_with("SELECT 1")
    connection.__exit__.assert_called_once()
    connection.cursor.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize("stage", ["connect", "query", "close"])
def test_private_driver_errors_are_replaced_and_capacity_is_released(
    connection_settings: PostgresConnectionSettings, driver: MagicMock, stage: str
):
    failure = psycopg.OperationalError(
        "password authentication failed " + SYNTHETIC_SECRET
    )
    if stage == "connect":
        driver.side_effect = failure
    elif stage == "query":
        driver.return_value.cursor.return_value.execute.side_effect = failure
    else:
        driver.return_value.__exit__.side_effect = failure
    with pytest.raises(ConnectionTestError) as caught:
        probe_connection(connection_settings)
    assert caught.value.code == "postgres_auth_failed"
    assert SYNTHETIC_SECRET not in str(caught.value)
    assert caught.value.__suppress_context__
    driver.side_effect = None
    driver.return_value.cursor.return_value.execute.side_effect = None
    driver.return_value.__exit__.side_effect = None
    for _ in range(5):
        probe_connection(connection_settings)


def test_unexpected_probe_result_is_not_success(
    connection_settings: PostgresConnectionSettings, driver: MagicMock
):
    driver.return_value.cursor.return_value.fetchone.return_value = (2,)
    with pytest.raises(ConnectionTestError, match="postgres_connection_error"):
        probe_connection(connection_settings)
    driver.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize(
    ("failure", "code", "status"),
    [
        (psycopg.errors.InvalidPassword("private"), "postgres_auth_failed", 502),
        (
            psycopg.errors.InvalidAuthorizationSpecification("private"),
            "postgres_auth_failed",
            502,
        ),
        (
            psycopg.OperationalError("password authentication failed"),
            "postgres_auth_failed",
            502,
        ),
        (
            psycopg.OperationalError("no pg_hba.conf entry; SSL off"),
            "postgres_auth_failed",
            502,
        ),
        (psycopg.errors.ConnectionTimeout("private"), "postgres_timeout", 504),
        (psycopg.errors.QueryCanceled("private"), "postgres_timeout", 504),
        (TimeoutError("private"), "postgres_timeout", 504),
        (psycopg.OperationalError("connection timed out"), "postgres_timeout", 504),
        (
            psycopg.OperationalError(
                "server does not support SSL, but SSL was required"
            ),
            "postgres_tls_error",
            502,
        ),
        (
            psycopg.OperationalError("SSL error: certificate verify failed"),
            "postgres_tls_error",
            502,
        ),
        (
            psycopg.OperationalError(
                'root certificate file "/private/ca" does not exist'
            ),
            "postgres_tls_error",
            502,
        ),
        (
            psycopg.errors.InvalidCatalogName("private"),
            "postgres_configuration_error",
            502,
        ),
        (
            psycopg.OperationalError('database "synthetic" does not exist'),
            "postgres_configuration_error",
            502,
        ),
        (
            psycopg.OperationalError("connection refused by ssl.example"),
            "postgres_network_error",
            502,
        ),
        (OSError("private"), "postgres_network_error", 502),
        (RuntimeError(SYNTHETIC_SECRET), "postgres_connection_error", 503),
    ],
)
def test_diagnostics_map_to_static_errors(failure: Exception, code: str, status: int):
    outcome = classify_failure(failure)
    assert (outcome.code, outcome.status) == (code, status)
    assert "private" not in outcome.message
    assert SYNTHETIC_SECRET not in outcome.message


def test_four_workers_keep_capacity_until_their_connections_close(
    connection_settings: PostgresConnectionSettings, monkeypatch: pytest.MonkeyPatch
):
    entered = Barrier(5)
    release = Event()

    def held_probe(*args: Any) -> None:
        entered.wait(timeout=5)
        assert release.wait(timeout=5)

    monkeypatch.setattr("app.connections.service._probe", held_probe)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(probe_connection, connection_settings) for _ in range(4)]
        try:
            entered.wait(timeout=5)
            with pytest.raises(ConnectionTestError, match="postgres_busy"):
                probe_connection(connection_settings)
        finally:
            release.set()
        for future in futures:
            future.result(timeout=5)
