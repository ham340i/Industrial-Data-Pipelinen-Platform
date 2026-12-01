# AI contribution: 50% or more AI-generated
"""Mena's reproduced cases through real libpq and the HTTP boundary (#135)."""

import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic, sleep
from typing import Any
from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.connections.deadline import probe_deadline
from app.connections.errors import ConnectionTestError, classify_failure
from app.connections.service import probe_connection
from app.schemas.connections import PostgresConnectionSettings
from tests.postgres_wire import Mode, WireServer
from tests.test_postgres_connections import PAYLOAD, SYNTHETIC_SECRET


@pytest.fixture(autouse=True)
def isolated_postgres_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.setenv("LPS_SECRET_TEST_DB", SYNTHETIC_SECRET)


def settings_for(server: WireServer, **overrides: Any) -> PostgresConnectionSettings:
    return PostgresConnectionSettings.model_validate(
        {**PAYLOAD, "host": "127.0.0.1", "port": server.port, **overrides}
    )


def test_authenticated_silent_server_times_out_and_releases_every_slot(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setattr("app.connections.service.QUERY_TIMEOUT_SECONDS", 0.25)
    # Peer teardown precedes pool shutdown even if a regression blocks a worker.
    with ThreadPoolExecutor(max_workers=4) as pool, ExitStack() as stack:
        peers = [stack.enter_context(WireServer("silent")) for _ in range(4)]
        started = monotonic()
        futures = [pool.submit(probe_connection, settings_for(peer)) for peer in peers]
        for future in futures:
            with pytest.raises(ConnectionTestError, match="postgres_timeout"):
                future.result(timeout=4)
        assert monotonic() - started < 4
        assert all(peer.authenticated.is_set() for peer in peers)
        assert all(peer.query_received.is_set() for peer in peers)
    # A fifth real driver call is admitted after the timed-out workers finish.
    with WireServer("cleartext") as peer:
        with pytest.raises(ConnectionTestError, match="postgres_auth_failed"):
            probe_connection(settings_for(peer))
    assert SYNTHETIC_SECRET not in caplog.text


@pytest.mark.parametrize("mode", ["cleartext", "md5", "trust"])
def test_real_libpq_refuses_weak_or_absent_authentication_without_sending_secret(
    mode: Mode, caplog: pytest.LogCaptureFixture
):
    with WireServer(mode) as peer:
        with pytest.raises(ConnectionTestError, match="postgres_auth_failed"):
            probe_connection(settings_for(peer))
    assert not any(kind == b"p" for kind, _ in peer.received)
    assert SYNTHETIC_SECRET not in caplog.text


@pytest.mark.parametrize(
    ("state", "message", "code"),
    [
        (
            "28P01",
            'password authentication failed for user "timeout_reader"',
            "postgres_auth_failed",
        ),
        (
            "3D000",
            'database "timeout_logs" does not exist',
            "postgres_configuration_error",
        ),
        (
            "3D000",
            'database "sslmode_audit" does not exist',
            "postgres_configuration_error",
        ),
        ("53300", "sorry, too many clients already", "postgres_unavailable"),
        ("57P03", "the database system is starting up", "postgres_unavailable"),
    ],
)
def test_connection_time_fatal_responses_have_correct_codes(
    state: str,
    message: str,
    code: str,
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
):
    with WireServer("fatal", state=state, message=message) as peer:
        payload = settings_for(peer, user="timeout_reader", database="sslmode_audit")
        response = client.post("/api/v1/connections/test", json=payload.model_dump())
    assert response.status_code == (503 if code == "postgres_unavailable" else 502)
    assert response.json()["error"]["code"] == code
    assert message not in caplog.text + response.text
    assert SYNTHETIC_SECRET not in caplog.text + response.text


@pytest.mark.parametrize("word", ["timeout", "sslmode", "tls", "certificate"])
@pytest.mark.parametrize("kind", ["host", "user", "database"])
def test_quoted_names_cannot_change_error_classification(word: str, kind: str):
    name = f"{word}-db.example.org" if kind == "host" else f"{word}_reader"
    if kind == "host":
        text, code = (
            f'connection to server at "{name}" failed: Connection refused',
            "postgres_network_error",
        )
    elif kind == "user":
        text, code = (
            f'password authentication failed for user "{name}"',
            "postgres_auth_failed",
        )
    else:
        text, code = f'database "{name}" does not exist', "postgres_configuration_error"
    assert classify_failure(psycopg.OperationalError(text)).code == code


@pytest.mark.parametrize("name", ["PGHOSTADDR", "PGSERVICE"])
def test_destination_overrides_fail_before_driver_or_secret_access(
    name: str,
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setenv(name, "synthetic-private-override")
    monkeypatch.delenv("LPS_SECRET_TEST_DB")
    connect = MagicMock()
    monkeypatch.setattr("app.connections.service.psycopg.connect", connect)
    response = client.post("/api/v1/connections/test", json=PAYLOAD)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "postgres_environment_conflict"
    assert "synthetic-private-override" not in response.text + caplog.text
    connect.assert_not_called()


def test_unknown_error_logs_only_type_state_and_correlation(
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
):
    class BrokenDriver(psycopg.Error):
        sqlstate = "XX000"

    def fail(**kwargs: Any) -> None:
        raise BrokenDriver(SYNTHETIC_SECRET + " private-host private-database")

    monkeypatch.setattr("app.connections.service.psycopg.connect", fail)
    response = client.post(
        "/api/v1/connections/test",
        json=PAYLOAD,
        headers={"X-Correlation-ID": "review-135"},
    )
    assert response.status_code == 503
    assert "BrokenDriver" in caplog.text and "sqlstate=XX000" in caplog.text
    assert "review-135" in caplog.text
    assert not any(record.exc_info for record in caplog.records)
    for private in (SYNTHETIC_SECRET, "private-host", "private-database"):
        assert private not in response.text + caplog.text


def test_cancelled_deadline_keeps_driver_socket_open_and_cannot_fire_later():
    first, second = socket.socketpair()
    try:
        with probe_deadline(first.fileno(), 0.1):
            second.sendall(b"ok")
            assert first.recv(2) == b"ok"
        sleep(0.15)
        second.sendall(b"still-open")
        assert first.recv(10) == b"still-open"
    finally:
        first.close()
        second.close()


def test_deadline_interrupts_read_and_maps_to_timeout():
    first, second = socket.socketpair()
    try:
        with pytest.raises(TimeoutError), probe_deadline(first.fileno(), 0.1):
            first.recv(1)
    finally:
        first.close()
        second.close()
