# AI contribution: 50% or more AI-generated
"""Real HTTP boundary and non-disclosure checks for #135."""

import logging
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.test_postgres_connections import PAYLOAD, SYNTHETIC_SECRET

ENDPOINT = "/api/v1/connections/test"


def test_underlying_driver_diagnostics_are_private_even_at_debug(
    client: TestClient,
    connect: MagicMock,
    caplog: pytest.LogCaptureFixture,
):
    def noisy_driver(**kwargs: Any) -> MagicMock:
        logging.getLogger("psycopg").debug("private diagnostic: %s", SYNTHETIC_SECRET)
        logging.getLogger("psycopg").warning("private diagnostic: %s", SYNTHETIC_SECRET)
        return cast(MagicMock, connect.return_value)

    connect.side_effect = noisy_driver
    with caplog.at_level(logging.DEBUG, logger="psycopg"):
        response = client.post(ENDPOINT, json=PAYLOAD)
    assert response.status_code == 200
    assert SYNTHETIC_SECRET not in response.text + caplog.text


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    driver = MagicMock()
    driver.return_value.__enter__.return_value = driver.return_value
    cursor = driver.return_value.cursor.return_value
    cursor.__enter__.return_value = cursor
    cursor.fetchone.return_value = (1,)
    monkeypatch.setenv("LPS_SECRET_TEST_DB", SYNTHETIC_SECRET)
    monkeypatch.setattr("app.connections.service.psycopg.connect", driver)
    first, second = socket.socketpair()
    try:
        driver.return_value.fileno.return_value = first.fileno()
        yield driver
    finally:
        first.close()
        second.close()


def test_success_has_only_public_status_and_no_persistence(
    client: TestClient,
    connect: MagicMock,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    response = client.post(ENDPOINT, json=PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "message": "PostgreSQL connection succeeded.",
    }
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-correlation-id"]
    assert SYNTHETIC_SECRET not in response.text + caplog.text
    assert "reader" not in caplog.text
    connect.assert_called_once()
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert SYNTHETIC_SECRET.encode() not in path.read_bytes()


@pytest.mark.parametrize(
    ("failure", "code", "status"),
    [
        (
            psycopg.OperationalError(
                "password authentication failed " + SYNTHETIC_SECRET
            ),
            "postgres_auth_failed",
            502,
        ),
        (
            psycopg.OperationalError("could not translate host " + SYNTHETIC_SECRET),
            "postgres_network_error",
            502,
        ),
        (psycopg.errors.ConnectionTimeout(SYNTHETIC_SECRET), "postgres_timeout", 504),
        (
            psycopg.OperationalError("SSL error " + SYNTHETIC_SECRET),
            "postgres_tls_error",
            502,
        ),
        (RuntimeError(SYNTHETIC_SECRET), "postgres_connection_error", 503),
    ],
)
def test_private_errors_never_reach_logs_or_responses(
    client: TestClient,
    connect: MagicMock,
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
    code: str,
    status: int,
):
    connect.side_effect = failure
    response = client.post(
        ENDPOINT, json=PAYLOAD, headers={"X-Correlation-ID": "probe-135"}
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["correlation_id"] == "probe-135"
    assert response.headers["x-correlation-id"] == "probe-135"
    assert response.headers["cache-control"] == "no-store"
    assert SYNTHETIC_SECRET not in response.text + caplog.text
    assert not any(record.exc_info for record in caplog.records)


@pytest.mark.parametrize(
    "extra",
    [
        {"password": SYNTHETIC_SECRET},
        {"dsn": SYNTHETIC_SECRET},
        {"port": SYNTHETIC_SECRET},
    ],
)
def test_validation_never_echoes_rejected_credentials(
    client: TestClient,
    connect: MagicMock,
    caplog: pytest.LogCaptureFixture,
    extra: dict[str, Any],
):
    response = client.post(ENDPOINT, json={**PAYLOAD, **extra})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert response.headers["cache-control"] == "no-store"
    assert SYNTHETIC_SECRET not in response.text + caplog.text
    connect.assert_not_called()


def test_missing_secret_has_actionable_static_error(
    client: TestClient, connect: MagicMock, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("LPS_SECRET_TEST_DB")
    response = client.post(ENDPOINT, json=PAYLOAD)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "postgres_secret_unavailable"
    connect.assert_not_called()


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://untrusted.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_untrusted_web_pages_cannot_use_secrets_or_probe_hosts(
    client: TestClient, connect: MagicMock, headers: dict[str, str]
):
    response = client.post(ENDPOINT, json=PAYLOAD, headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "postgres_origin_denied"
    connect.assert_not_called()


@pytest.mark.parametrize("origin", ["http://localhost:3000", "http://127.0.0.1"])
def test_workbench_and_same_origin_are_supported(
    client: TestClient, connect: MagicMock, origin: str
):
    response = client.post(
        "http://127.0.0.1" + ENDPOINT, json=PAYLOAD, headers={"Origin": origin}
    )
    assert response.status_code == 200


def test_matching_untrusted_host_and_origin_cannot_rebind_to_the_api(
    client: TestClient, connect: MagicMock
):
    response = client.post(
        "http://attacker.example" + ENDPOINT,
        json=PAYLOAD,
        headers={"Origin": "http://attacker.example"},
    )
    assert response.status_code == 403
    connect.assert_not_called()


def test_openapi_contract_has_no_password_or_dsn(client: TestClient):
    schema = client.get("/openapi.json").json()["components"]["schemas"][
        "PostgresConnectionSettings"
    ]
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {
        "host",
        "port",
        "database",
        "user",
        "secret_ref",
        "sslmode",
    }
