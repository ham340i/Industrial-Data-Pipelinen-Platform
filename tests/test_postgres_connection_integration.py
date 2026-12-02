# AI contribution: 50% or more AI-generated
"""Actual PostgreSQL handshake/query tests, mandatory in backend CI (#135)."""

import os
from typing import Any

import pytest
from fastapi.testclient import TestClient

ENDPOINT = "/api/v1/connections/test"


@pytest.fixture
def postgres_payload() -> dict[str, Any]:
    host = os.environ.get("LPS_TEST_POSTGRES_HOST")
    if not host:
        if os.environ.get("LPS_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("Backend CI requires the PostgreSQL integration service")
        pytest.skip("Set LPS_TEST_POSTGRES_HOST to run real PostgreSQL integration")
    return {
        "host": host,
        "port": int(os.environ.get("LPS_TEST_POSTGRES_PORT", "5432")),
        "database": "lps_synthetic",
        "user": "lps_test",
        "secret_ref": "env:LPS_SECRET_CI_POSTGRES",
        "sslmode": "disable",
    }


def test_real_postgres_success_and_secret_stays_private(
    client: TestClient,
    postgres_payload: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
):
    response = client.post(ENDPOINT, json=postgres_payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ok"
    assert os.environ["LPS_SECRET_CI_POSTGRES"] not in response.text + caplog.text


def test_real_postgres_wrong_password_is_auth_failure(
    client: TestClient,
    postgres_payload: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    wrong = "synthetic-invalid-password-135"
    monkeypatch.setenv("LPS_SECRET_CI_POSTGRES", wrong)
    response = client.post(ENDPOINT, json=postgres_payload)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "postgres_auth_failed"
    assert wrong not in response.text + caplog.text


def test_real_postgres_missing_database_is_configuration_failure(
    client: TestClient, postgres_payload: dict[str, Any]
):
    response = client.post(
        ENDPOINT, json={**postgres_payload, "database": "lps_missing"}
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "postgres_configuration_error"


def test_real_postgres_required_tls_does_not_downgrade(
    client: TestClient, postgres_payload: dict[str, Any]
):
    # The stock CI PostgreSQL service deliberately does not enable TLS.
    response = client.post(ENDPOINT, json={**postgres_payload, "sslmode": "require"})
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "postgres_tls_error"
